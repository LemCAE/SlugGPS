package io.sluggps.tablet;

import android.content.Context;
import android.hardware.Camera;
import android.view.*;
import android.widget.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.concurrent.*;
import java.util.function.Consumer;

final class ScannerView extends SurfaceView implements SurfaceHolder.Callback {
    private final ExecutorService decoder=Executors.newSingleThreadExecutor();
    private Camera camera;
    private final Consumer<String> scanned;
    private final Runnable failure;

    ScannerView(Context context,Consumer<String> scanned,Runnable failure){
        super(context);this.scanned=scanned;this.failure=failure;
        getHolder().addCallback(this);
        Toast.makeText(context,"对准 SlugGPS 二维码，返回键取消",Toast.LENGTH_LONG).show();
    }
    public void surfaceCreated(SurfaceHolder holder){
        try {
            camera=Camera.open();
            camera.setPreviewDisplay(holder);
            Camera.Parameters p=camera.getParameters();
            if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)){
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
                camera.setParameters(p);
            }
            Camera.CameraInfo info=new Camera.CameraInfo();
            Camera.getCameraInfo(0,info);
            camera.setDisplayOrientation((info.orientation-getDisplay().getRotation()*90+360)%360);
            camera.startPreview();
            read();
        } catch(Exception ex){post(()->{if(!decoder.isShutdown()) failure.run();});}
    }
    private void read(){
        if(camera==null) return;
        camera.setOneShotPreviewCallback((bytes,c)->{
            if(camera!=c || bytes==null) return;
            Camera.Size size=c.getParameters().getPreviewSize();
            decoder.execute(()->{
                PlanarYUVLuminanceSource y=new PlanarYUVLuminanceSource(bytes,size.width,size.height,0,0,size.width,size.height,false);
                try{
                    String value=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(y))).getText();
                    post(()->{if(camera==c) scanned.accept(value);});
                }catch(ReaderException ex){postDelayed(this::read,120);}
            });
        });
    }
    public void surfaceChanged(SurfaceHolder h,int f,int w,int height){}
    public void surfaceDestroyed(SurfaceHolder h){release();}
    private void release(){if(camera!=null){camera.release();camera=null;}}
    void close(){release();decoder.shutdownNow();}
}
