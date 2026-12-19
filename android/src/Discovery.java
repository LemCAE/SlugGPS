package io.sluggps.tablet;

import android.content.Context;
import android.net.nsd.*;
import java.util.function.Consumer;
import java.util.ArrayDeque;

final class Discovery implements NsdManager.DiscoveryListener {
    private NsdManager manager;
    private Consumer<String> result;
    private final ArrayDeque<NsdServiceInfo> queue=new ArrayDeque<>();
    private boolean resolving;

    synchronized void start(Context context,Consumer<String> callback){
        if(manager!=null) return;
        manager=context.getSystemService(NsdManager.class);
        result=callback;
        try{manager.discoverServices("_sluggps._tcp.",NsdManager.PROTOCOL_DNS_SD,this);}
        catch(RuntimeException ex){manager=null;}
    }
    synchronized void stop(){
        if(manager!=null) try{manager.stopServiceDiscovery(this);}catch(IllegalArgumentException ignored){}
        manager=null;queue.clear();
    }
    public void onDiscoveryStarted(String type){}
    public void onDiscoveryStopped(String type){}
    public void onStopDiscoveryFailed(String type,int error){}
    public void onStartDiscoveryFailed(String type,int error){stop();}
    public void onServiceLost(NsdServiceInfo info){}
    public synchronized void onServiceFound(NsdServiceInfo info){
        if(manager==null || queue.size()>=10) return;
        queue.add(info);next();
    }
    private synchronized void next(){
        if(manager==null || resolving || queue.isEmpty()) return;
        resolving=true;
        manager.resolveService(queue.remove(),new NsdManager.ResolveListener(){
            public void onResolveFailed(NsdServiceInfo info,int error){done(null);}
            public void onServiceResolved(NsdServiceInfo info){
                done(info.getHost()==null?null:Endpoint.parse(info.getHost().getHostAddress()+":"+info.getPort()));
            }
        });
    }
    private synchronized void done(String addr){
        if(manager!=null && addr!=null) result.accept(addr);
        resolving=false;next();
    }
}
