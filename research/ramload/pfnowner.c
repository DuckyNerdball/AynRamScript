/* pfnowner: who holds the pages that keep a memory block from going offline.
 *   pfnowner <block> [<block> ...]
 * A block can only be switched off when the kernel can move or free every page in it. For each
 * block given, the pages that are neither free (buddy) nor on the LRU lists (file cache and app
 * memory, which the kernel can move) are counted by kind: slab, page table, mapped by a process,
 * part of a larger (compound) allocation, or other kernel memory. They are also counted by the
 * memory cgroup they are charged to (/proc/kpagecgroup, an inode number; 0 = none), and every
 * process that maps one of them is listed with the mapping (/proc/<pid>/smaps and pagemap).
 * Mappings of devices (GPU, dma-buf) show no Rss in smaps but are read too. Last, the graphics
 * buffers (dma-buf) each process holds open are listed by exporter, as a hint to who owns the
 * graphics memory, whether or not it lies in these blocks.
 * Needs root: without it pagemap shows no page numbers.
 * Build: python -m ziglang cc -target aarch64-linux-musl -static -O2 -s -o pfnowner pfnowner.c */
#include <ctype.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define BIT(n) (1ULL << (n))
enum { LRU = 5, SLAB = 7, BUDDY = 10, MMAP = 11, ANON = 12, HEAD = 15, TAIL = 16, HUGE = 17,
       NOPAGE = 20, THP = 22, OFFLINE = 23, PGTABLE = 26 };

static uint64_t ppb;                      /* pages per block */
static int nb;
static long blk[64];
static uint64_t *fl[64], *cg[64];         /* flags and memory cgroup of every page */

static int stuck(uint64_t f) {
    return !(f & (BIT(BUDDY) | BIT(LRU) | BIT(NOPAGE) | BIT(OFFLINE) | BIT(THP) | BIT(HUGE)));
}

static const char *kind(uint64_t f) {
    if (f & BIT(SLAB)) return "slab";
    if (f & BIT(PGTABLE)) return "pagetable";
    if (f & BIT(MMAP)) return "mapped";
    if (f & (BIT(HEAD) | BIT(TAIL))) return "compound";
    return "other";
}

static int read_range(const char *file, uint64_t first, uint64_t n, uint64_t *out) {
    int fd = open(file, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t got = pread(fd, out, n * 8, (off_t)(first * 8));
    close(fd);
    return got == (ssize_t)(n * 8) ? 0 : -1;
}

struct hit { int b, pid, count; char comm[32], path[200]; uint64_t flags; };
static struct hit hits[4096];
static int nhits;

static void add_hit(int b, int pid, const char *comm, const char *path, uint64_t f) {
    for (int i = 0; i < nhits; i++)
        if (hits[i].b == b && hits[i].pid == pid && !strcmp(hits[i].path, path)) { hits[i].count++; return; }
    if (nhits == 4096) return;
    struct hit *h = &hits[nhits++];
    h->b = b; h->pid = pid; h->count = 1; h->flags = f;
    snprintf(h->comm, sizeof h->comm, "%s", comm);
    snprintf(h->path, sizeof h->path, "%s", path);
}

static void scan_process(int pid) {
    char name[64], comm[32] = "?", line[1024], path[200] = "";
    snprintf(name, sizeof name, "/proc/%d/comm", pid);
    FILE *c = fopen(name, "r");
    if (c) { if (fgets(comm, sizeof comm, c)) comm[strcspn(comm, "\n")] = 0; fclose(c); }
    snprintf(name, sizeof name, "/proc/%d/smaps", pid);
    FILE *s = fopen(name, "r");
    if (!s) return;
    snprintf(name, sizeof name, "/proc/%d/pagemap", pid);
    int pm = open(name, O_RDONLY);
    if (pm < 0) { fclose(s); return; }
    unsigned long start = 0, end = 0;
    int device = 0;                       /* a GPU or dma-buf mapping: Rss says 0, read it anyway */
    static uint64_t buf[4096];
    while (fgets(line, sizeof line, s)) {
        unsigned long a, b; int n = 0;
        if (sscanf(line, "%lx-%lx %*s %*s %*s %*s %n", &a, &b, &n) == 2) {
            start = a; end = b;
            path[0] = 0;
            if (n > 0) { snprintf(path, sizeof path, "%s", line + n); path[strcspn(path, "\n")] = 0; }
            if (!path[0]) snprintf(path, sizeof path, "[anonymous]");
            device = (strstr(path, "kgsl") || strstr(path, "dmabuf") || strstr(path, "dma_buf") ||
                      !strncmp(path, "/dev/", 5)) && end - start <= (1UL << 30);
            continue;
        }
        long rss;
        if (sscanf(line, "Rss: %ld kB", &rss) != 1 || (rss == 0 && !device)) continue;
        for (unsigned long v = start; v < end; ) {
            unsigned long cnt = (end - v) / 4096;
            if (cnt > 4096) cnt = 4096;
            ssize_t got = pread(pm, buf, cnt * 8, (off_t)(v / 4096 * 8));
            if (got <= 0) break;
            cnt = (unsigned long)got / 8;
            for (unsigned long i = 0; i < cnt; i++) {
                uint64_t e = buf[i];
                if (!(e >> 63)) continue;                 /* not present */
                uint64_t pfn = e & ((1ULL << 55) - 1);
                if (!pfn) continue;
                for (int k = 0; k < nb; k++) {
                    uint64_t first = (uint64_t)blk[k] * ppb;
                    if (pfn >= first && pfn < first + ppb) {
                        uint64_t f = fl[k][pfn - first];
                        if (stuck(f)) add_hit(k, pid, comm, path, f);
                    }
                }
            }
            v += cnt * 4096;
        }
    }
    close(pm);
    fclose(s);
}

/* graphics buffers a process holds open, by exporter: count and size, each buffer once */
struct dma { int pid; char comm[32], exp[48]; long n; unsigned long long bytes; };
static struct dma dmas[2048];
static int ndmas;

static void scan_dmabufs(int pid) {
    char dir[64], link[256], name[400], line[256], comm[32] = "?";
    snprintf(dir, sizeof dir, "/proc/%d/comm", pid);
    FILE *c = fopen(dir, "r");
    if (c) { if (fgets(comm, sizeof comm, c)) comm[strcspn(comm, "\n")] = 0; fclose(c); }
    snprintf(dir, sizeof dir, "/proc/%d/fd", pid);
    DIR *d = opendir(dir);
    if (!d) return;
    static unsigned long seen[8192];
    int nseen = 0;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (!isdigit((unsigned char)e->d_name[0])) continue;
        snprintf(name, sizeof name, "%s/%s", dir, e->d_name);
        ssize_t l = readlink(name, link, sizeof link - 1);
        if (l <= 0) continue;
        link[l] = 0;
        if (!strstr(link, "dmabuf")) continue;
        snprintf(name, sizeof name, "/proc/%d/fdinfo/%s", pid, e->d_name);
        FILE *f = fopen(name, "r");
        if (!f) continue;
        unsigned long long size = 0; unsigned long ino = 0; char exp[48] = "?";
        while (fgets(line, sizeof line, f)) {
            sscanf(line, "size: %llu", &size);
            sscanf(line, "ino: %lu", &ino);
            if (!strncmp(line, "exp_name:", 9)) { sscanf(line + 9, "%47s", exp); }
        }
        fclose(f);
        int dup = 0;
        for (int i = 0; i < nseen; i++) if (ino && seen[i] == ino) { dup = 1; break; }
        if (dup) continue;
        if (nseen < 8192) seen[nseen++] = ino;
        int j = 0;
        while (j < ndmas && !(dmas[j].pid == pid && !strcmp(dmas[j].exp, exp))) j++;
        if (j == ndmas) {
            if (ndmas == 2048) continue;
            ndmas++;
            dmas[j].pid = pid; dmas[j].n = 0; dmas[j].bytes = 0;
            snprintf(dmas[j].comm, sizeof dmas[j].comm, "%s", comm);
            snprintf(dmas[j].exp, sizeof dmas[j].exp, "%s", exp);
        }
        dmas[j].n++;
        dmas[j].bytes += size;
    }
    closedir(d);
}

static int by_bytes(const void *a, const void *b) {
    unsigned long long x = ((const struct dma *)a)->bytes, y = ((const struct dma *)b)->bytes;
    return x < y ? 1 : x > y ? -1 : 0;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: pfnowner <block> [<block> ...]\n"); return 2; }
    FILE *f = fopen("/sys/devices/system/memory/block_size_bytes", "r");
    unsigned long long bsz = 0;
    if (!f || fscanf(f, "%llx", &bsz) != 1) { fprintf(stderr, "no block size\n"); return 1; }
    fclose(f);
    ppb = bsz / 4096;
    for (int i = 1; i < argc && nb < 64; i++) blk[nb++] = atol(argv[i]);
    for (int k = 0; k < nb; k++) {
        fl[k] = calloc(ppb, 8); cg[k] = calloc(ppb, 8);
        uint64_t first = (uint64_t)blk[k] * ppb;
        if (read_range("/proc/kpageflags", first, ppb, fl[k])) { printf("block %ld: cannot read /proc/kpageflags\n", blk[k]); return 1; }
        int have_cg = !read_range("/proc/kpagecgroup", first, ppb, cg[k]);
        long n_free = 0, n_lru = 0, n_stuck = 0, n_kind[5] = {0};
        const char *kinds[5] = { "slab", "pagetable", "mapped", "compound", "other" };
        for (uint64_t i = 0; i < ppb; i++) {
            uint64_t x = fl[k][i];
            if (x & BIT(BUDDY)) n_free++;
            else if (x & BIT(LRU)) n_lru++;
            if (!stuck(x)) continue;
            n_stuck++;
            for (int j = 0; j < 5; j++) if (!strcmp(kind(x), kinds[j])) n_kind[j]++;
        }
        printf("block %ld (pfn %llu): free %ld, LRU %ld, kept by the kernel %ld:", blk[k],
               (unsigned long long)first, n_free, n_lru, n_stuck);
        for (int j = 0; j < 5; j++) printf(" %s %ld", kinds[j], n_kind[j]);
        printf("\n");
        if (have_cg) {                      /* the cgroups those pages are charged to */
            uint64_t ino[64]; long cnt[64]; int nino = 0;
            for (uint64_t i = 0; i < ppb; i++) {
                if (!stuck(fl[k][i])) continue;
                int j = 0;
                while (j < nino && ino[j] != cg[k][i]) j++;
                if (j == nino && nino < 64) { ino[nino] = cg[k][i]; cnt[nino++] = 0; }
                if (j < nino) cnt[j]++;
            }
            printf("  memory cgroup (inode: pages):");
            for (int j = 0; j < nino; j++) printf(" %llu: %ld", (unsigned long long)ino[j], cnt[j]);
            printf("\n");
        } else printf("  /proc/kpagecgroup cannot be read\n");
        printf("  pages kept, first 30 (pfn flags kind cgroup):\n");
        int shown = 0;
        for (uint64_t i = 0; i < ppb && shown < 30; i++) {
            if (!stuck(fl[k][i])) continue;
            /* a long run of tail pages is shown by its head only */
            if ((fl[k][i] & BIT(TAIL)) && i > 0 && (fl[k][i - 1] & (BIT(TAIL) | BIT(HEAD)))) continue;
            printf("    %llu %016llx %s %llu\n", (unsigned long long)(first + i), (unsigned long long)fl[k][i],
                   kind(fl[k][i]), have_cg ? (unsigned long long)cg[k][i] : 0ULL);
            shown++;
        }
    }
    DIR *d = opendir("/proc");
    struct dirent *e;
    int procs = 0;
    while (d && (e = readdir(d))) {
        if (!isdigit((unsigned char)e->d_name[0])) continue;
        scan_process(atoi(e->d_name));
        scan_dmabufs(atoi(e->d_name));
        procs++;
    }
    if (d) closedir(d);
    printf("\nprocesses that map those pages (%d processes looked at):\n", procs);
    if (!nhits) printf("  none\n");
    for (int i = 0; i < nhits; i++)
        printf("  block %ld: %s (pid %d) %d pages, flags %016llx, %s\n", blk[hits[i].b], hits[i].comm, hits[i].pid,
               hits[i].count, (unsigned long long)hits[i].flags, hits[i].path);
    qsort(dmas, ndmas, sizeof dmas[0], by_bytes);
    unsigned long long total = 0;
    for (int i = 0; i < ndmas; i++) total += dmas[i].bytes;
    printf("\ngraphics buffers (dma-buf) held open, %.1f MB in all, the 40 biggest holders:\n", total / 1048576.0);
    for (int i = 0; i < ndmas && i < 40; i++)
        printf("  %8.1f MB %5ld buffers  %-24s %s (pid %d)\n", dmas[i].bytes / 1048576.0, dmas[i].n, dmas[i].exp,
               dmas[i].comm, dmas[i].pid);
    return 0;
}
