package android.view;
import android.os.Looper;
// Compile-time stand-in for the hidden class of the same name; the real one is used on the device.
public abstract class InputEventReceiver {
    public InputEventReceiver(InputChannel inputChannel, Looper looper) {}
    public void onInputEvent(InputEvent event) {}
    public final void finishInputEvent(InputEvent event, boolean handled) {}
    public void dispose() {}
}
