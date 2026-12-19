package io.sluggps.tablet;

import java.net.URI;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.Proxy;

final class Endpoint {
    static String parse(String text) {
        try {
            String raw = text.trim();
            URI u = URI.create(raw.contains("://") ? raw : "http://" + raw);
            String[] octets = u.getHost().split("\\.");
            if (!"http".equals(u.getScheme()) || octets.length != 4 || u.getUserInfo()!=null ||
                u.getQuery()!=null || u.getFragment()!=null || !u.getPath().matches("/?")) return null;
            for (String n : octets) if (!n.matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(n)>255) return null;
            int a=Integer.parseInt(octets[0]), b=Integer.parseInt(octets[1]);
            if (!(a==10 || a==192 && b==168 || a==172 && b>=16 && b<=31)) return null;
            int port=u.getPort()==-1 ? 8765 : u.getPort();
            if (port<1 || port>65535) return null;
            return "http://"+u.getHost()+(port==80 ? "" : ":"+port);
        } catch (RuntimeException e) { return null; }
    }

    static boolean available(String base) {
        HttpURLConnection http=null;
        try {
            http=(HttpURLConnection)new URL(base+"/").openConnection(Proxy.NO_PROXY);
            http.setConnectTimeout(2500);
            http.setReadTimeout(3500);
            http.setInstanceFollowRedirects(false);
            http.setUseCaches(false);
            String marker=http.getHeaderField("X-SlugGPS");
            return http.getResponseCode()==200 && marker!=null && marker.startsWith("1/");
        } catch (java.io.IOException e) { return false; }
        finally { if(http!=null) http.disconnect(); }
    }
}
