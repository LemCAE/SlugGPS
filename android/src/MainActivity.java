package io.sluggps.tablet;

import android.app.*;
import android.content.*;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.graphics.*;
import android.content.res.ColorStateList;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;

public final class MainActivity extends Activity {
    static final int BG=0xff0c1b1f, PANEL=0xff162b30, GREEN=0xff83f5d2, TEXT=0xffeffafa, MUTED=0xffabc3c5;
    private SharedPreferences prefs;
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final ExecutorService network=Executors.newSingleThreadExecutor();
    private final Discovery discovery=new Discovery();
    private WebView map;
    private ScannerView scanner;
    private TextView status;
    private EditText input;
    private LinearLayout found;
    private boolean foreground;
    private int generation;
    private String connecting;

    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable box(int color){
        GradientDrawable bg=new GradientDrawable();
        bg.setColor(color); bg.setCornerRadius(dp(14)); return bg;
    }
    private TextView label(String text,int size,int color){
        TextView t=new TextView(this);
        t.setText(text); t.setTextSize(size); t.setTextColor(color); t.setPadding(0,dp(6),0,dp(6));
        return t;
    }
    private Button button(String name,boolean accent,Runnable action){
        Button b=new Button(this);
        b.setText(name); b.setAllCaps(false); b.setTextSize(16);
        b.setTextColor(accent?BG:TEXT); b.setBackground(box(accent?GREEN:0xff294349));
        b.setOnClickListener(v->action.run());
        return b;
    }
    private void apply(){
        Window w=getWindow();
        boolean active=map!=null && foreground;
        if(active && prefs.getBoolean("awake",true)) w.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else w.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        WindowManager.LayoutParams p=w.getAttributes();
        p.screenBrightness=active ? prefs.getFloat("light",-1f) : -1f;
        w.setAttributes(p);
        w.getDecorView().setSystemUiVisibility(active && prefs.getBoolean("full",true) ?
            View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY:0);
        int mode=prefs.getInt("orientation",0);
        setRequestedOrientation(!active || mode==0 ? ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED :
            mode==1 ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE : ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT);
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        prefs=getSharedPreferences("tablet",MODE_PRIVATE);
        getWindow().setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(BG));
        home();
        String last=prefs.getString("last","");
        if(!last.isEmpty() && prefs.getBoolean("auto",true)) connect(last);
    }
    private void clear(){
        generation++; connecting=null; discovery.stop();
        if(scanner!=null){scanner.close();scanner=null;}
        if(map!=null){
            WebView old=map; map=null;
            ((ViewGroup)old.getParent()).removeView(old);
            old.stopLoading(); old.destroy();
        }
    }
    private void home(){
        clear(); apply();
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(BG); scroll.setFillViewport(true);
        LinearLayout center=new LinearLayout(this);
        center.setGravity(Gravity.CENTER); center.setPadding(dp(18),dp(36),dp(18),dp(36));
        scroll.addView(center);
        LinearLayout card=new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL); card.setPadding(dp(24),dp(22),dp(24),dp(22));
        GradientDrawable panel=box(PANEL);
        panel.setStroke(dp(1),0xff315052);
        card.setBackground(panel);
        center.addView(card,new LinearLayout.LayoutParams(Math.min(dp(500),getResources().getDisplayMetrics().widthPixels-dp(36)),-2));
        TextView title=label("SlugGPS",32,GREEN);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setCompoundDrawablesWithIntrinsicBounds(R.drawable.compass,0,0,0);
        title.setCompoundDrawablePadding(dp(12)); title.setGravity(Gravity.CENTER_VERTICAL);
        card.addView(title);
        card.addView(label("连接雨世界地图",21,TEXT));
        card.addView(label("与游戏电脑连接同一网络，在 Remix 中开启局域网访问。",14,MUTED));
        input=new EditText(this); input.setSingleLine(true); input.setHint("电脑 IPv4 地址，默认端口 8765");
        input.setText(prefs.getString("last","")); input.setTextColor(TEXT);input.setHintTextColor(MUTED);
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        input.setOnEditorActionListener((v,a,e)->{connect(input.getText().toString());return true;});
        input.setBackground(box(BG)); input.setPadding(dp(14),dp(10),dp(14),dp(10));
        input.setTextSize(16);input.setMinHeight(dp(50));
        LinearLayout.LayoutParams field=new LinearLayout.LayoutParams(-1,-2);
        field.setMargins(0,dp(10),0,dp(14));
        card.addView(input,field);
        LinearLayout row=new LinearLayout(this);
        row.addView(button("连接地图",true,()->connect(input.getText().toString())),new LinearLayout.LayoutParams(0,dp(50),1));
        row.addView(new Space(this),dp(10),1);
        row.addView(button("扫码连接",false,this::scan),new LinearLayout.LayoutParams(0,dp(50),1));
        card.addView(row);
        status=label("正在查找局域网服务，也可直接输入地址",14,MUTED);
        card.addView(status);
        found=new LinearLayout(this);found.setOrientation(LinearLayout.VERTICAL);card.addView(found);
        for(String addr:prefs.getString("history","").split(",")) if(!addr.isEmpty()) addServer(addr,"最近使用");
        card.addView(button("显示与连接设置",false,this::settings));
        setContentView(scroll);
        if(foreground) discover();
    }
    private void addServer(String base,String type){
        if(found.findViewWithTag(base)!=null) return;
        Button b=button(type+"   "+base.substring(7),false,()->connect(base));b.setTag(base);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,dp(46));lp.bottomMargin=dp(8);
        found.addView(b,lp);
    }
    private void discover(){
        discovery.start(this,base->runOnUiThread(()->{
            if(map==null && scanner==null && connecting==null){
                addServer(base,"局域网");status.setText("发现地图服务，点击地址连接");
            }
        }));
    }
    private void connect(String address){
        String base=Endpoint.parse(address);
        if(base==null){status.setText("请输入局域网 IPv4 地址，例如 192.168.5.2:8765");return;}
        input.setText(base); connecting=base; probe(base,++generation,0);
    }
    private void probe(String base,int id,int attempt){
        if(id!=generation || !foreground) return;
        status.setText("正在连接 "+base);
        network.execute(()->{
            boolean ok=Endpoint.available(base);
            runOnUiThread(()->{
                if(id!=generation || !foreground) return;
                if(ok){showMap(base);return;}
                int seconds=Math.min(12,2+attempt*2);
                status.setText("未找到 SlugGPS，请核对局域网地址。"+seconds+" 秒后重试，返回键取消");
                handler.postDelayed(()->probe(base,id,attempt+1),seconds*1000L);
            });
        });
    }
    private void showMap(String base){
        clear();
        String history=base;
        int count=1;
        for(String old:prefs.getString("history","").split(","))
            if(!old.isEmpty() && !old.equals(base) && count++<3) history+=","+old;
        prefs.edit().putString("history",history).putString("last",base).apply();
        map=new WebView(this);map.setBackgroundColor(BG);
        WebSettings s=map.getSettings();
        s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);s.setAllowContentAccess(false);
        map.setWebViewClient(new WebViewClient(){
            private boolean allowed(Uri u){
                return base.equals(u.getScheme()+"://"+u.getAuthority());
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return !allowed(r.getUrl());}
            @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
                String scheme=r.getUrl().getScheme();
                if(allowed(r.getUrl()) || "blob".equals(scheme) || "data".equals(scheme)) return null;
                return new WebResourceResponse("text/plain","utf-8",null);
            }
            @Override public void onReceivedError(WebView v,WebResourceRequest req,WebResourceError error){
                if(req.isForMainFrame()) handler.post(()->{if(map==v){home();connect(base);}});
            }
            @Override public void onPageFinished(WebView v,String url){
                if(v==map) v.evaluateJavascript("document.getElementById('full')?.setAttribute('hidden','')",null);
            }
        });
        map.setWebChromeClient(new WebChromeClient());
        setContentView(map);apply();map.loadUrl(base+"/");
        Toast.makeText(this,"返回键打开显示设置或切换电脑",Toast.LENGTH_LONG).show();
    }
    private void settings(){
        LinearLayout body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(24),dp(18),dp(24),dp(18));
        TextView header=label("显示与连接",21,TEXT);
        header.setTypeface(Typeface.DEFAULT_BOLD);
        body.addView(header);
        body.addView(label("仅在 SlugGPS 中生效",13,MUTED));
        int[][] states={{android.R.attr.state_checked},{}};
        ColorStateList thumb=new ColorStateList(states,new int[]{GREEN,MUTED});
        ColorStateList track=new ColorStateList(states,new int[]{0xff397c72,0xff385054});
        String[] keys={"awake","full","auto"}, names={"地图常亮","沉浸式全屏","启动时自动连接上次的电脑"};
        for(int i=0;i<keys.length;i++){
            String key=keys[i];Switch b=new Switch(this);b.setText(names[i]);b.setMinHeight(dp(48));
            b.setTextColor(TEXT);b.setTextSize(16);b.setThumbTintList(thumb);b.setTrackTintList(track);
            b.setChecked(prefs.getBoolean(key,true));
            b.setOnCheckedChangeListener((v,on)->{prefs.edit().putBoolean(key,on).apply();apply();});
            body.addView(b);
        }
        String[] modes={"跟随系统","横屏","竖屏"};
        Button rotate=button("地图方向 · "+modes[prefs.getInt("orientation",0)],false,()->{});
        rotate.setOnClickListener(v->{int i=(prefs.getInt("orientation",0)+1)%3;
            prefs.edit().putInt("orientation",i).apply();rotate.setText("地图方向 · "+modes[i]);apply();});
        LinearLayout.LayoutParams layout=new LinearLayout.LayoutParams(-1,dp(48));
        layout.setMargins(0,dp(6),0,dp(14));body.addView(rotate,layout);
        TextView brightness=label("",15,TEXT);
        body.addView(brightness);
        SeekBar bar=new SeekBar(this);bar.setMax(100);bar.setProgress(Math.max(0,(int)(100*prefs.getFloat("light",-1))));
        brightness.setText(lightText(bar.getProgress()));
        bar.setMinHeight(dp(44));bar.setProgressTintList(ColorStateList.valueOf(GREEN));
        bar.setThumbTintList(ColorStateList.valueOf(GREEN));
        bar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onStartTrackingTouch(SeekBar b){}
            public void onStopTrackingTouch(SeekBar b){}
            public void onProgressChanged(SeekBar b,int n,boolean user){
                brightness.setText(lightText(n));
                prefs.edit().putFloat("light",n==0?-1f:Math.max(.05f,n/100f)).apply();apply();
            }
        });
        body.addView(bar);
        ScrollView scroll=new ScrollView(this);scroll.addView(body);
        Dialog dialog=new Dialog(this);
        dialog.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout actions=new LinearLayout(this);
        if(map!=null){
            actions.addView(button("切换电脑",false,()->{dialog.dismiss();home();}),new LinearLayout.LayoutParams(0,dp(48),1));
            actions.addView(new Space(this),dp(12),1);
        }
        actions.addView(button("完成",true,dialog::dismiss),new LinearLayout.LayoutParams(0,dp(48),1));
        body.addView(actions);
        dialog.setContentView(scroll);
        dialog.getWindow().setBackgroundDrawable(box(PANEL));
        dialog.show();
        dialog.getWindow().setLayout(Math.min(dp(448),getResources().getDisplayMetrics().widthPixels-dp(32)),-2);
    }
    private String lightText(int n){
        return "地图亮度    " + (n==0 ? "跟随系统" : Math.max(5,n)+"%");
    }
    private void scan(){
        if(checkSelfPermission(android.Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED){
            requestPermissions(new String[]{android.Manifest.permission.CAMERA},1);return;
        }
        clear();
        scanner=new ScannerView(this,value->{home();connect(value);},()->{home();status.setText("相机不可用，请手动输入地址");});
        setContentView(scanner);
    }
    @Override public void onRequestPermissionsResult(int code,String[] p,int[] grants){
        super.onRequestPermissionsResult(code,p,grants);
        if(grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED) scan();
        else status.setText("未授权相机，仍可手动连接");
    }
    @Override public void onBackPressed(){
        if(map!=null) settings();
        else if(scanner!=null || connecting!=null) home();
        else super.onBackPressed();
    }
    @Override public void onResume(){
        super.onResume();foreground=true;
        if(map!=null) map.onResume();
        else if(scanner==null){discover();if(connecting!=null) probe(connecting,++generation,0);}
        apply();
    }
    @Override public void onPause(){
        foreground=false;discovery.stop();
        if(scanner!=null) home();
        if(map!=null) map.onPause();
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        super.onPause();
    }
    @Override public void onDestroy(){clear();handler.removeCallbacksAndMessages(null);network.shutdownNow();super.onDestroy();}
}
