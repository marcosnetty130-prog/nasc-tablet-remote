package main
import ("bufio";"context";"crypto/tls";"crypto/hmac";"crypto/rand";"crypto/x509";"crypto/sha256";"encoding/hex";"encoding/json";"path/filepath";"sync";"strconv";"errors";"fmt";"io";"net";"net/http";"net/url";"os";"os/exec";"strings";"regexp";"time")
const base="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/"
const rel="https://github.com/marcosnetty130-prog/nasc-tablet-remote/releases/download/yt-cache-latest/"
var asset=regexp.MustCompile("^nasc-[a-f0-9]{24}\\.mp4$")
// Accept any public HTTP(S) media origin. Dial only resolved public addresses.
func allowed(u *url.URL)bool {
 if u==nil||u.User!=nil||u.Hostname()==""||u.Fragment!="" {return false}
 if u.Scheme=="https"{return u.Port()==""||u.Port()=="443"}
 if u.Scheme=="http"{return u.Port()==""||u.Port()=="80"}
 return false
}
var specialCIDRs=[]string{"0.0.0.0/8","100.64.0.0/10","192.0.0.0/24","192.0.2.0/24","198.18.0.0/15","198.51.100.0/24","203.0.113.0/24","240.0.0.0/4","2001:db8::/32","64:ff9b::/96","64:ff9b:1::/48","2001::/32","2002::/16"}
func publicIP(ip net.IP)bool {
 if ip==nil||!ip.IsGlobalUnicast()||ip.IsPrivate()||ip.IsLoopback()||ip.IsLinkLocalUnicast()||ip.IsMulticast(){return false}
 for _,s:=range specialCIDRs{_,n,_:=net.ParseCIDR(s);if n.Contains(ip){return false}}
 return true
}
func dohLookup(ctx context.Context,roots *x509.CertPool,host string)([]net.IPAddr,error){
 if net.ParseIP(host)!=nil{return []net.IPAddr{{IP:net.ParseIP(host)}},nil}
 if len(host)>253||!regexp.MustCompile("^[A-Za-z0-9.-]+$").MatchString(host){return nil,errors.New("invalid hostname")}
 for _,provider:=range []struct{ip,name,path string}{{"1.1.1.1","cloudflare-dns.com","/dns-query"},{"8.8.8.8","dns.google","/resolve"}}{
  t:=&http.Transport{Proxy:nil,TLSClientConfig:&tls.Config{RootCAs:roots,ServerName:provider.name,MinVersion:tls.VersionTLS12},DisableKeepAlives:true,DialContext:func(c context.Context,n,a string)(net.Conn,error){return (&net.Dialer{Timeout:4*time.Second}).DialContext(c,"tcp",net.JoinHostPort(provider.ip,"443"))}}
  c:=&http.Client{Transport:t,Timeout:5*time.Second,CheckRedirect:func(r *http.Request,via []*http.Request)error{return errors.New("DoH redirect")}}
  q:=url.Values{"name":[]string{host},"type":[]string{"A"}}
  req,e:=http.NewRequestWithContext(ctx,"GET","https://"+provider.name+provider.path+"?"+q.Encode(),nil);if e!=nil{continue};req.Header.Set("Accept","application/dns-json")
  resp,e:=c.Do(req);if e!=nil{t.CloseIdleConnections();continue}
  raw,e:=io.ReadAll(io.LimitReader(resp.Body,65537));resp.Body.Close();t.CloseIdleConnections()
  if e!=nil||resp.StatusCode!=200||len(raw)>65536{continue}
  var answer struct{Status int;Answer []struct{Type int;Data string}}
  if json.Unmarshal(raw,&answer)!=nil||answer.Status!=0{continue}
  out:=[]net.IPAddr{}
  for _,a:=range answer.Answer{if a.Type==1{ip:=net.ParseIP(a.Data);if !publicIP(ip){return nil,errors.New("nonpublic DoH result")};out=append(out,net.IPAddr{IP:ip})}}
  if len(out)>0{return out,nil}
 }
 return nil,errors.New("DNS unavailable")
}
func publicDial(resolver *net.Resolver,roots *x509.CertPool)func(context.Context,string,string)(net.Conn,error){
 return func(ctx context.Context,network,address string)(net.Conn,error){
  host,port,e:=net.SplitHostPort(address);if e!=nil||(port!="80"&&port!="443"){return nil,errors.New("invalid destination")}
  dnsCtx,cancel:=context.WithTimeout(ctx,3*time.Second);ips,e:=resolver.LookupIPAddr(dnsCtx,host);cancel();if e!=nil||len(ips)==0{ips,e=dohLookup(ctx,roots,host);if e!=nil{return nil,e}}
  if len(ips)==0{return nil,errors.New("no public DNS result")}
  for _,v:=range ips{if !publicIP(v.IP){return nil,errors.New("nonpublic destination")}}
  d:=&net.Dialer{Timeout:10*time.Second};var last error
  for _,v:=range ips{conn,e:=d.DialContext(ctx,network,net.JoinHostPort(v.IP.String(),port));if e==nil{return conn,nil};last=e}
  return nil,last
 }
}
func main(){if err:=fetch();err!=nil{fmt.Fprintln(os.Stderr,"FETCH_FAILED:",err);os.Exit(1)}}
func fetch()error{
 if len(os.Args)!=4{return errors.New("usage: evergreen-fetch MODE CA_FILE OUTPUT")}
 mode,ca,dst:=os.Args[1],os.Args[2],os.Args[3]
 if mode=="serve"{return serve(ca,dst)}
 var src string;var max int64=262144
 if regexp.MustCompile("^episodes-[0-9]{1,8}$").MatchString(mode){src="https://api.tvmaze.com/shows/"+strings.TrimPrefix(mode,"episodes-")+"/episodes";max=2*1024*1024}
 if src==""{switch mode{case "youtube":src=base+"youtube_feed.json";case "channels":src=base+"channels_validated.json";case "movies":src=base+"cine_catalog.json";case "cine_playable":src=base+"cine_catalog_playable.jsonl";max=4*1024*1024;case "index_movies":src=base+"discovery_movies.jsonl";max=2*1024*1024;case "index_series":src=base+"discovery_series.jsonl";max=2*1024*1024;default:if !asset.MatchString(mode){return errors.New("invalid mode")};src=rel+mode;max=8*1024*1024}}
 if mode=="movies"||mode=="channels"||mode=="youtube"||mode=="index_movies"||mode=="index_series"||mode=="cine_playable"{src+="?refresh="+strconv.FormatInt(time.Now().Unix()/60,10)}
 c,err:=client(ca);if err!=nil{return err}
 req,err:=http.NewRequestWithContext(context.Background(),"GET",src,nil);if err!=nil{return err};req.Header.Set("User-Agent","NASC-Everest-Bridge/2");req.Header.Set("Cache-Control","no-cache");req.Header.Set("Pragma","no-cache")
 resp,err:=c.Do(req);if err!=nil{if ue,ok:=err.(*url.Error);ok{return fmt.Errorf("HTTPS request failed: %v",ue.Err)};return errors.New("HTTPS request failed")};defer resp.Body.Close();if resp.StatusCode!=200{return fmt.Errorf("HTTP_%d",resp.StatusCode)}
 if resp.ContentLength>max{return errors.New("size limit")}
 f,err:=os.OpenFile(dst+".part",os.O_CREATE|os.O_TRUNC|os.O_WRONLY,0600);if err!=nil{return err};defer os.Remove(dst+".part")
 n,err:=io.Copy(f,io.LimitReader(resp.Body,max+1));if err==nil&&n>max{err=errors.New("size limit")};if err==nil{err=f.Sync()};closeErr:=f.Close();if err!=nil{return err};if closeErr!=nil{return closeErr};if err=os.Rename(dst+".part",dst);err!=nil{return err};if mode=="movies"{if e:=mergeMovies(c,dst);e!=nil{fmt.Fprintln(os.Stderr,"MANUAL_MOVIES_UNAVAILABLE")}};fmt.Printf("FETCH_OK %d\n",n);return nil
}

func mergeMovies(c *http.Client,dst string)error{
 req,e:=http.NewRequest("GET",base+"movies_validated.json?refresh="+strconv.FormatInt(time.Now().Unix()/60,10),nil);if e!=nil{return e}
 req.Header.Set("User-Agent","NASC-Everest-Bridge/2")
 r,e:=c.Do(req);if e!=nil{return e};defer r.Body.Close()
 if r.StatusCode!=200{return errors.New("manual movie feed unavailable")}
 b,e:=io.ReadAll(io.LimitReader(r.Body,262145));if e!=nil||len(b)>262144{return errors.New("manual feed limit")}
 raw,e:=os.ReadFile(dst);if e!=nil{return e}
 var main map[string]json.RawMessage;var extra struct{Items []json.RawMessage `json:"items"`}
 if json.Unmarshal(raw,&main)!=nil||json.Unmarshal(b,&extra)!=nil{return errors.New("invalid movie feeds")}
 var rows []json.RawMessage;if json.Unmarshal(main["items"],&rows)!=nil{return errors.New("invalid movie catalog")}
 seen:=map[string]bool{};for _,row:=range rows{var v struct{ID string `json:"id"`};if json.Unmarshal(row,&v)==nil{seen[v.ID]=true}}
 for _,row:=range extra.Items{var v struct{ID string `json:"id"`;Direct bool `json:"direct_stream"`;Validation string `json:"validation"`}
  if json.Unmarshal(row,&v)!=nil||!v.Direct||v.Validation!="runner_probe"||seen[v.ID]||!mediaID.MatchString(v.ID){continue}
  if len(rows)>=60{break};rows=append(rows,row);seen[v.ID]=true
 }
 out,e:=json.Marshal(rows);if e!=nil{return e};main["items"]=out;out,e=json.Marshal(main);if e!=nil||len(out)>262144{return errors.New("merged feed limit")}
 tmp:=dst+".merge";defer os.Remove(tmp);if e=os.WriteFile(tmp,out,0600);e!=nil{return e};return os.Rename(tmp,dst)
}
func client(ca string)(*http.Client,error){
 raw,err:=os.ReadFile(ca);if err!=nil{return nil,err};roots:=x509.NewCertPool();if !roots.AppendCertsFromPEM(raw){return nil,errors.New("no trust roots")}
 dns:=[]string{};for _,key:=range []string{"net.dns1","net.dns2","dhcp.wlan0.dns1","dhcp.wlan0.dns2"}{b,_:=exec.Command("/system/bin/getprop",key).Output();v:=strings.TrimSpace(string(b));if net.ParseIP(v)!=nil{dns=append(dns,v)}};resolver:=&net.Resolver{PreferGo:true,Dial:func(ctx context.Context,network,address string)(net.Conn,error){var last error;for _,server:=range dns{conn,e:=(&net.Dialer{Timeout:3*time.Second}).DialContext(ctx,network,net.JoinHostPort(server,"53"));if e==nil{return conn,nil};last=e};return nil,last}};tr:=&http.Transport{Proxy:nil,DialContext:publicDial(resolver,roots),TLSClientConfig:&tls.Config{RootCAs:roots,MinVersion:tls.VersionTLS12},TLSHandshakeTimeout:8*time.Second,ResponseHeaderTimeout:10*time.Second,DisableKeepAlives:true}
 c:=&http.Client{Transport:tr,Timeout:45*time.Second,CheckRedirect:func(r *http.Request,via []*http.Request)error{if len(via)>=5||!allowed(r.URL){return errors.New("redirect rejected")};return nil}}

 return c,nil
}

const sbt="https://dai.google.com/linear/hls/event/1XSOdtQ0SH2G8OEmEfGgjQ/master.m3u8"
type itemRef struct{u string;until time.Time}
type proxy struct{c *http.Client;dir string;mu sync.Mutex;refs map[string]itemRef;sem chan struct{};twistMu sync.Mutex;twistOriginCache string;twistUntil time.Time;twistRemote *http.Client;twistLAN *http.Client}
func serve(ca,dir string)error{
 c,e:=client(ca);if e!=nil{return e}
 tr:=c.Transport.(*http.Transport).Clone();tr.ResponseHeaderTimeout=90*time.Second;tr.DisableKeepAlives=false
 noRedirect:=func(r *http.Request,via []*http.Request)error{return http.ErrUseLastResponse}
 remote:=&http.Client{Transport:tr,CheckRedirect:noRedirect}
 lan:=&http.Client{Transport:&http.Transport{Proxy:nil,DialContext:func(ctx context.Context,network,address string)(net.Conn,error){if address!="192.168.0.81:8787"{return nil,errors.New("LAN destination")};return (&net.Dialer{Timeout:2*time.Second}).DialContext(ctx,network,address)},ResponseHeaderTimeout:90*time.Second},CheckRedirect:noRedirect}
 p:=&proxy{c:c,dir:dir,refs:map[string]itemRef{},sem:make(chan struct{},3),twistRemote:remote,twistLAN:lan}
 h:=&http.Server{Addr:"127.0.0.1:8081",Handler:p,ReadHeaderTimeout:5*time.Second,WriteTimeout:0,IdleTimeout:5*time.Second,MaxHeaderBytes:8192}
 go func(){for{time.Sleep(10*time.Second);if os.Getppid()==1{os.Exit(0)}}}();return h.ListenAndServe()
}
var mediaID=regexp.MustCompile("^[A-Za-z0-9_-]{1,80}$")
func(p *proxy) tvSource(id string)string {
 if !mediaID.MatchString(id){return ""}
 b,e:=os.ReadFile(filepath.Join(p.dir,"channels.json"));if e!=nil||len(b)>262144{return ""}
 var feed struct{Items []struct{ID string `json:"id"`;URL string `json:"url"`;Selected string `json:"selected_url"`;Validation string `json:"validation"`} `json:"items"`}
 if json.Unmarshal(b,&feed)!=nil{return ""}
 for _,i:=range feed.Items{if i.ID==id&&(i.Validation=="runner_probe"||i.Validation=="last_known_good"){if i.Selected!=""{return i.Selected};return i.URL}}
 return ""
}
func tvAllowed(u *url.URL)bool{return allowed(u)}
func (p *proxy) add(u string)(string,error){
 x,e:=url.Parse(u);if e!=nil||!tvAllowed(x){return "",errors.New("invalid segment origin")}
 h:=sha256.Sum256([]byte(u));id:=hex.EncodeToString(h[:16]);p.mu.Lock();defer p.mu.Unlock()
 now:=time.Now();for k,v:=range p.refs{if v.until.Before(now){delete(p.refs,k)}}
 if len(p.refs)>=512{for k:=range p.refs{delete(p.refs,k);break}}
 p.refs[id]=itemRef{u,now.Add(3*time.Minute)}
 ext:=".ts";if strings.HasSuffix(x.Path,".m3u8"){ext=".m3u8"}else if strings.HasSuffix(x.Path,".key"){ext=".key"};return "http://127.0.0.1:8081/s/"+id+ext,nil
}
func (p *proxy) lookup(id string)string{p.mu.Lock();defer p.mu.Unlock();v,ok:=p.refs[id];if !ok||v.until.Before(time.Now()){return ""};return v.u}
var uriAttr=regexp.MustCompile(`URI="([^"]+)"`)
var resolution=regexp.MustCompile(`RESOLUTION=([0-9]+)x([0-9]+)`)
func (p *proxy) playlist(raw string,baseURL *url.URL)(string,error){
 lines:=strings.Split(strings.ReplaceAll(raw,"\r\n","\n"),"\n")
 // Pick the lowest AVC baseline variant; do not advertise incompatible HD variants.
 if strings.Contains(raw,"#EXT-X-STREAM-INF:"){
  best:="";rate:=99999999
  for i,l:=range lines{if !strings.HasPrefix(l,"#EXT-X-STREAM-INF:")||(strings.Contains(l,"CODECS=")&&!strings.Contains(strings.ToLower(l),"avc1.42"))||i+1>=len(lines){continue};m:=resolution.FindStringSubmatch(l);if len(m)!=3{continue};w,_:=strconv.Atoi(m[1]);h,_:=strconv.Atoi(m[2]);if w>640||h>360||w*h>=rate{continue};next:=strings.TrimSpace(lines[i+1]);if next==""||strings.HasPrefix(next,"#"){continue};rate=w*h;best=next}
  if best==""{return "",errors.New("no compatible variant")}
  u,e:=baseURL.Parse(best);if e!=nil{return "",e};path,e:=p.add(u.String());if e!=nil{return "",e};return "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=700000,CODECS=\"avc1.42e00d,mp4a.40.2\"\n"+path+"\n",nil
 }
 if !strings.Contains(raw,"#EXTM3U"){return "",errors.New("invalid HLS")}
 for i,line:=range lines{
  line=strings.TrimSpace(line);if line==""{continue};if strings.HasPrefix(line,"#EXT-X-VERSION:"){lines[i]="#EXT-X-VERSION:3";continue};if strings.HasPrefix(line,"#EXT-X-PROGRAM-DATE-TIME:")||strings.HasPrefix(line,"#EXT-X-DISCONTINUITY-SEQUENCE:"){lines[i]="";continue};if strings.HasPrefix(line,"#EXT-X-MAP:"){return "",errors.New("fragmented MP4 unsupported")}
  if !strings.HasPrefix(line,"#"){u,e:=baseURL.Parse(line);if e!=nil{return "",e};v,e:=p.add(u.String());if e!=nil{return "",e};lines[i]=v;continue}
  var attrErr error
  lines[i]=uriAttr.ReplaceAllStringFunc(line,func(m string)string{v:=uriAttr.FindStringSubmatch(m);u,e:=baseURL.Parse(v[1]);if e!=nil{attrErr=e;return m};path,e:=p.add(u.String());if e!=nil{attrErr=e;return m};return "URI=\""+path+"\""})
  if attrErr!=nil{return "",attrErr}
 }
 return strings.Join(lines,"\n"),nil
}
func (p *proxy) ServeHTTP(w http.ResponseWriter,r *http.Request){
 if strings.HasPrefix(r.URL.Path,"/twist/"){p.twist(w,r);return}
 if r.Method!="GET"&&r.Method!="HEAD"{http.Error(w,"method",405);return}
 if strings.HasPrefix(r.URL.Path,"/cine/"){p.cine(w,r);return}
 select{case p.sem<-struct{}{}:defer func(){<-p.sem}();default:http.Error(w,"busy",503);return}
 src:=""
 if strings.HasPrefix(r.URL.Path,"/tv/"){parts:=strings.Split(strings.TrimPrefix(r.URL.Path,"/tv/"),"/");if len(parts)==2&&(parts[1]=="index.m3u8"||parts[1]=="video.mp4"){src=p.tvSource(parts[0])}}else if strings.HasPrefix(r.URL.Path,"/s/"){id:=strings.TrimPrefix(r.URL.Path,"/s/");if dot:=strings.IndexByte(id,'.');dot>=0{id=id[:dot]};src=p.lookup(id)}
 u,e:=url.Parse(src);if src==""||e!=nil||!tvAllowed(u){http.NotFound(w,r);return}
 req,e:=http.NewRequestWithContext(r.Context(),"GET",src,nil);if e!=nil{http.Error(w,"request",502);return}
 req.Header.Set("User-Agent","NASC-Everest/1");if v:=r.Header.Get("Range");v!=""{req.Header.Set("Range",v)}
 resp,e:=p.c.Do(req);if e!=nil{http.Error(w,"upstream",502);return};defer resp.Body.Close()
 if !tvAllowed(resp.Request.URL)||(resp.StatusCode!=200&&resp.StatusCode!=206){http.Error(w,"upstream",502);return}
 typ:=resp.Header.Get("Content-Type")
 if strings.Contains(strings.ToLower(typ),"mpegurl")||strings.HasSuffix(resp.Request.URL.Path,".m3u8")||strings.HasSuffix(strings.ToLower(u.Path),".m3u8"){
  b,e:=io.ReadAll(io.LimitReader(resp.Body,262145));if e!=nil||len(b)>262144{http.Error(w,"playlist size",502);return}
  data,e:=p.playlist(string(b),resp.Request.URL);if e!=nil{http.Error(w,"playlist incompatible",502);return}
  if strings.Contains(data,"#EXT-X-STREAM-INF:"){
   var variant string
   for _,line:=range strings.Split(data,"\n"){if strings.HasPrefix(line,"http://127.0.0.1:8081/s/"){id:=strings.TrimPrefix(line,"http://127.0.0.1:8081/s/");id=strings.Split(id,".")[0];variant=p.lookup(id);break}}
   if variant==""{http.Error(w,"variant missing",502);return}
   req2,e:=http.NewRequestWithContext(r.Context(),"GET",variant,nil);if e!=nil{http.Error(w,"variant",502);return}
   rr,e:=p.c.Do(req2);if e!=nil{http.Error(w,"variant fetch",502);return};defer rr.Body.Close()
   if rr.StatusCode!=200||!tvAllowed(rr.Request.URL){http.Error(w,"variant upstream",502);return}
   bb,e:=io.ReadAll(io.LimitReader(rr.Body,262145));if e!=nil||len(bb)>262144{http.Error(w,"variant size",502);return}
   data,e=p.playlist(string(bb),rr.Request.URL);if e!=nil||strings.Contains(data,"#EXT-X-STREAM-INF:"){http.Error(w,"variant incompatible",502);return}
  }
  w.Header().Set("Content-Type","application/vnd.apple.mpegurl");w.Header().Set("Cache-Control","no-store");w.Header().Set("Content-Length",strconv.Itoa(len(data)));if r.Method=="GET"{io.WriteString(w,data)};return
 }
 if resp.ContentLength>8*1024*1024{http.Error(w,"segment size",502);return}
 for _,h:=range []string{"Content-Type","Content-Length","Content-Range","Accept-Ranges"}{if v:=resp.Header.Get(h);v!=""{w.Header().Set(h,v)}}
 w.WriteHeader(resp.StatusCode);if r.Method=="GET"{io.Copy(w,io.LimitReader(resp.Body,8*1024*1024))}
}

var cineID=regexp.MustCompile("^cine-[a-f0-9]{20}$")
var cineRange=regexp.MustCompile("^bytes=([0-9]+-[0-9]*|-[0-9]+)$")
const cineRelease="https://github.com/marcosnetty130-prog/nasc-tablet-remote/releases/download/cine-pt-stream-v1/"
func(p *proxy) cine(w http.ResponseWriter,r *http.Request){
 select{case p.sem<-struct{}{}:defer func(){<-p.sem}();default:http.Error(w,"busy",503);return}
 name:=strings.TrimPrefix(r.URL.Path,"/cine/");poster:=strings.HasSuffix(name,".jpg")
 id:=strings.TrimSuffix(strings.TrimSuffix(name,".mp4"),".jpg")
 if !mediaID.MatchString(id)||(!poster&&!strings.HasSuffix(name,".mp4")){http.NotFound(w,r);return}
 b,e:=os.ReadFile(filepath.Join(p.dir,"movies.json"));if e!=nil||len(b)>262144{http.NotFound(w,r);return}
 var feed struct{Items []struct{ID string `json:"id"`;Language string `json:"audio_language"`;Origin string `json:"origin_url"`;Poster string `json:"poster_origin"`;License string `json:"license"`;Direct bool `json:"direct_stream"`;Validation string `json:"validation"`}`json:"items"`}
 if json.Unmarshal(b,&feed)!=nil{http.NotFound(w,r);return}
 src:="";direct:=false
 for _,i:=range feed.Items{if i.ID==id{if i.Direct&&i.Validation=="runner_probe"{direct=true}else if !cineID.MatchString(id)||i.License==""{continue};src=i.Origin;if poster{src=i.Poster};break}}
 // Scan the complete playable index only when the legacy window does not contain the selected ID.
 if src==""{
  f,err:=os.Open(filepath.Join(p.dir,"cine_playable.jsonl"));if err==nil{
   info,statErr:=f.Stat()
   if statErr==nil&&info.Size()<=4*1024*1024{
    scanner:=bufio.NewScanner(f);scanner.Buffer(make([]byte,4096),32768)
    for scanner.Scan(){
     var x struct{ID string `json:"id"`;Origin string `json:"origin_url"`;Poster string `json:"poster_origin"`;Direct bool `json:"direct_stream"`;Validation string `json:"validation"`}
     if json.Unmarshal(scanner.Bytes(),&x)==nil&&x.ID==id&&x.Direct&&x.Validation=="runner_probe"{direct=true;src=x.Origin;if poster{src=x.Poster};break}
    }
   };f.Close()
  }
 }
 ext:=".mp4";if poster{ext=".jpg"}
 if direct{u,e:=url.Parse(src);if e!=nil||!allowed(u){http.NotFound(w,r);return}}else{
  prefix:=cineRelease+id+"-";if !strings.HasPrefix(src,prefix)||!regexp.MustCompile("^[a-f0-9]{24}"+regexp.QuoteMeta(ext)+"$").MatchString(strings.TrimPrefix(src,prefix)){http.NotFound(w,r);return}
 }
 rang:=r.Header.Get("Range");if rang!=""&&!cineRange.MatchString(rang){http.Error(w,"range",416);return}
 // Stream directly, without disk storage, from the HTTPS origin.
 c:=*p.c;c.Timeout=0
 ctx,cancel:=context.WithTimeout(r.Context(),2*time.Hour);defer cancel()
 req,e:=http.NewRequestWithContext(ctx,r.Method,src,nil);if e!=nil{http.Error(w,"request",502);return}
 req.Header.Set("User-Agent","NASC-Everest-Cine/1");req.Header.Set("Accept-Encoding","identity");if rang!=""{req.Header.Set("Range",rang)}
 resp,e:=c.Do(req);if e!=nil{http.Error(w,"source unavailable",502);return};defer resp.Body.Close()
 if resp.StatusCode!=200&&resp.StatusCode!=206&&resp.StatusCode!=416{http.Error(w,"source unavailable",502);return}
 if rang!=""&&resp.StatusCode==200&&!strings.HasPrefix(rang,"bytes=0-"){http.Error(w,"range unsupported",502);return}
 if poster&&resp.ContentLength>262144{http.Error(w,"poster limit",502);return}
 for _,h:=range []string{"Content-Length","Content-Range","Accept-Ranges"}{if v:=resp.Header.Get(h);v!=""{w.Header().Set(h,v)}}
 if poster{w.Header().Set("Content-Type","image/jpeg")}else{w.Header().Set("Content-Type","video/mp4")}
 w.Header().Set("Cache-Control","no-store")
 http.NewResponseController(w).SetWriteDeadline(time.Time{})
 w.WriteHeader(resp.StatusCode)
 if r.Method=="GET"{if poster{io.Copy(w,io.LimitReader(resp.Body,262144))}else{io.CopyBuffer(w,resp.Body,make([]byte,32768))}}
}


const twistLocal = "http://192.168.0.81:8787"
const twistLoop = "http://127.0.0.1:8081/twist/"
var twistHost=regexp.MustCompile("^(?:[a-z0-9-]+\\.trycloudflare\\.com|[a-z0-9-]+\\.(?:app\\.lhr\\.life|lhr\\.life|lhr\\.rocks|lhrtunnel\\.link)|[a-f0-9]{10,40}\\.localhost\\.run)$")
var twistToken=regexp.MustCompile("^[A-Za-z0-9_-]{43,128}$")
var twistPath=regexp.MustCompile("^(?:tv\\.json|cine\\.json|queue\\.json|art\\.png|art/[A-Za-z0-9_-]{1,80}\\.jpg|media/[A-Za-z0-9_-]{1,80}/(?:index\\.m3u8|video\\.mp4|seg[0-9]{8}\\.ts)|release/[A-Za-z0-9_-]{1,80}|yt/[A-Za-z0-9_-]{11}/(?:index\\.m3u8|video\\.mp4|seg[0-9]{8}\\.ts))$")
var twistSeg=regexp.MustCompile("^seg[0-9]{8}\\.ts$")
type twistDiscovery struct { Schema int `json:"schema"`; Origin string `json:"origin"`; Issued int64 `json:"issued_at"`; Expires int64 `json:"expires_at"`; Signature string `json:"signature"` }
func twistVerify(raw,key []byte,now int64)(twistDiscovery,error){
 var m twistDiscovery
 if len(raw)>8192||len(key)!=32||json.Unmarshal(raw,&m)!=nil{return m,errors.New("discovery schema")}
 u,e:=url.Parse(m.Origin)
 if e!=nil||u.Scheme!="https"||u.User!=nil||u.Port()!=""||u.Path!=""||u.RawQuery!=""||u.Fragment!=""||!twistHost.MatchString(u.Hostname())||m.Origin!="https://"+u.Hostname(){return m,errors.New("discovery origin")}
 if m.Schema!=1||m.Issued>now+300||m.Expires<=now||m.Expires<=m.Issued||m.Expires-m.Issued>21600{return m,errors.New("discovery expiry")}
 sig,e:=hex.DecodeString(m.Signature);if e!=nil{return m,errors.New("discovery signature")}
 mac:=hmac.New(sha256.New,key);fmt.Fprintf(mac,"nasc-discovery-v1\n%s\n%d\n%d\n",m.Origin,m.Issued,m.Expires)
 if !hmac.Equal(sig,mac.Sum(nil)){return m,errors.New("discovery signature")}
 return m,nil
}
func twistRead(dir string)(string,[]byte,error){
 a,e:=os.ReadFile(filepath.Join(dir,"twist_stream.key"));if e!=nil{return "",nil,e}
 token:=strings.TrimSpace(string(a));if !twistToken.MatchString(token){return "",nil,errors.New("stream credential")}
 b,e:=os.ReadFile(filepath.Join(dir,"twist_discovery.key"));if e!=nil{return "",nil,e}
 key,e:=hex.DecodeString(strings.TrimSpace(string(b)));if e!=nil||len(key)!=32{return "",nil,errors.New("discovery credential")}
 return token,key,nil
}
func (p *proxy) twistLANProof(ctx context.Context,key []byte)bool{
 nonce:=make([]byte,24);if _,e:=rand.Read(nonce);e!=nil{return false}
 challenge:=hex.EncodeToString(nonce)
 c,cancel:=context.WithTimeout(ctx,1500*time.Millisecond);defer cancel()
 req,e:=http.NewRequestWithContext(c,"GET",twistLocal+"/nasc/lan-proof?challenge="+challenge,nil);if e!=nil{return false}
 resp,e:=p.twistLAN.Do(req);if e!=nil{return false};defer resp.Body.Close()
 raw,e:=io.ReadAll(io.LimitReader(resp.Body,129));if e!=nil||resp.StatusCode!=200{return false}
 sig,e:=hex.DecodeString(strings.TrimSpace(string(raw)));if e!=nil{return false}
 mac:=hmac.New(sha256.New,key);fmt.Fprintf(mac,"nasc-lan-proof-v1\n%s\n",challenge)
 return hmac.Equal(sig,mac.Sum(nil))
}
func (p *proxy) twistOrigin(ctx context.Context,key []byte,refresh bool)(string,error){
 p.twistMu.Lock();defer p.twistMu.Unlock()
 _,forceErr:=os.Stat(filepath.Join(p.dir,"twist_force_external"));force:=forceErr==nil
 now:=time.Now()
 if !refresh&&p.twistOriginCache!=""&&now.Before(p.twistUntil)&&(!force||p.twistOriginCache!=twistLocal){return p.twistOriginCache,nil}
 if !force&&p.twistLANProof(ctx,key){p.twistOriginCache=twistLocal;p.twistUntil=now.Add(30*time.Second);return twistLocal,nil}
 req,e:=http.NewRequestWithContext(ctx,"GET",base+"server_discovery.json?refresh="+strconv.FormatInt(now.Unix()/30,10),nil)
 if e!=nil{return "",e}
 req.Header.Set("Cache-Control","no-cache");req.Header.Set("User-Agent","NASC-Everest-Discovery/1")
 resp,e:=p.twistRemote.Do(req)
 if e==nil{
  raw,readErr:=io.ReadAll(io.LimitReader(resp.Body,8193));resp.Body.Close()
  if readErr==nil&&resp.StatusCode==200{
   m,ve:=twistVerify(raw,key,now.Unix())
   if ve==nil{
    dst:=filepath.Join(p.dir,"twist_discovery.cached.json")
    if os.WriteFile(dst+".part",raw,0600)==nil{os.Rename(dst+".part",dst)}
    p.twistOriginCache=m.Origin;p.twistUntil=now.Add(30*time.Second);if time.Unix(m.Expires,0).Before(p.twistUntil){p.twistUntil=time.Unix(m.Expires,0)}
    return m.Origin,nil
   }
  }
 }
 raw,e:=os.ReadFile(filepath.Join(p.dir,"twist_discovery.cached.json"))
 if e==nil{m,ve:=twistVerify(raw,key,now.Unix());if ve==nil{p.twistOriginCache=m.Origin;p.twistUntil=now.Add(10*time.Second);return m.Origin,nil}}
 return "",errors.New("discovery unavailable")
}
func twistCatalog(raw []byte)([]byte,error){
 var j map[string]interface{}
 if len(raw)>262144||json.Unmarshal(raw,&j)!=nil{return nil,errors.New("catalog format")}
 if j["schema"]!=float64(1){return nil,errors.New("catalog schema")}
 rows,ok:=j["items"].([]interface{});if !ok{return nil,errors.New("catalog items")}
 for _,r:=range rows{
  item,ok:=r.(map[string]interface{});if !ok{return nil,errors.New("catalog item")}
  id,ok:=item["id"].(string);if !ok||!mediaID.MatchString(id){return nil,errors.New("catalog id")}
  old,_:=item["stream_url"].(string)
  suffix:="index.m3u8";if strings.HasSuffix(old,"/video.mp4"){suffix="video.mp4"}
  item["stream_url"]=twistLoop+"media/"+id+"/"+suffix
  item["poster_url"]=twistLoop+"art/"+id+".jpg";item["logo"]=item["poster_url"]
 }
 return json.Marshal(j)
}
func twistPlaylist(raw []byte)([]byte,error){
 if len(raw)>262144||!strings.HasPrefix(string(raw),"#EXTM3U"){return nil,errors.New("playlist format")}
 for _,line:=range strings.Split(string(raw),"\n"){
  line=strings.TrimSpace(line)
  if line==""{continue}
  if strings.HasPrefix(line,"#"){if strings.Contains(line,"URI="){return nil,errors.New("unexpected playlist URI")};continue}
  if !twistSeg.MatchString(line){return nil,errors.New("unexpected segment")}
 }
 return raw,nil
}
func (p *proxy) twist(w http.ResponseWriter,r *http.Request){
 path:=strings.TrimPrefix(r.URL.Path,"/twist/")
 token,key,e:=twistRead(p.dir);if e!=nil{http.Error(w,"bridge not provisioned",503);return}
 if path=="status"&&r.Method=="GET"{
  o,e:=p.twistOrigin(r.Context(),key,false);if e!=nil{http.Error(w,"discovery unavailable",503);return}
  mode:="external";if o==twistLocal{mode="lan"}
  w.Header().Set("Content-Type","application/json");json.NewEncoder(w).Encode(map[string]string{"mode":mode,"discovery":"verified"});return
 }
 if !twistPath.MatchString(path){http.NotFound(w,r);return}
 release:=strings.HasPrefix(path,"release/")
 if (release&&r.Method!="POST")||(!release&&r.Method!="GET"&&r.Method!="HEAD"){http.Error(w,"method",405);return}
 if r.ContentLength>0{http.Error(w,"body",400);return}
 query:=r.URL.Query()
 for k,v:=range query{if (path!="tv.json"&&path!="cine.json")||(k!="page"&&k!="q"&&k!="category")||len(v)!=1||len(v[0])>100{http.Error(w,"query",400);return}}
 rangeHeader:=r.Header.Get("Range");if rangeHeader!=""&&(!strings.HasSuffix(path,".mp4")||!cineRange.MatchString(rangeHeader)){http.Error(w,"range",400);return}
 select{case p.sem<-struct{}{}:defer func(){<-p.sem}();default:http.Error(w,"busy",503);return}
 ctx,cancel:=context.WithTimeout(r.Context(),10*time.Minute);defer cancel()
 endpoint:="/everest/"+token+"/"+path
 if strings.HasPrefix(path,"yt/"){endpoint="/yt/"+token+"/"+strings.TrimPrefix(path,"yt/")}
 var resp *http.Response
 for attempt:=0;attempt<2;attempt++{
  o,oe:=p.twistOrigin(ctx,key,attempt>0);if oe!=nil{break}
  u:=o+endpoint;if len(query)>0{u+="?"+query.Encode()}
  req,re:=http.NewRequestWithContext(ctx,r.Method,u,nil);if re!=nil{break}
  req.Header.Set("X-Stream-Key",token);req.Header.Set("User-Agent","NASC-Everest-Bridge/3")
  if rangeHeader!=""{req.Header.Set("Range",rangeHeader)}
  c:=p.twistRemote;if o==twistLocal{c=p.twistLAN}
  resp,e=c.Do(req)
  if e==nil&&resp!=nil{if (resp.StatusCode==502||resp.StatusCode==503||resp.StatusCode==504)&&attempt==0{resp.Body.Close();resp=nil;continue};break}
  if resp!=nil{resp.Body.Close();resp=nil}
  if release{break}
 }
 if resp==nil{http.Error(w,"upstream unavailable",502);return};defer resp.Body.Close()
 if resp.StatusCode!=200&&resp.StatusCode!=206{status:=resp.StatusCode;if status<400||status>599{status=502};w.WriteHeader(status);return}
 w.Header().Set("Cache-Control","no-store")
 if r.Method=="GET"&&(path=="tv.json"||path=="cine.json"||strings.HasSuffix(path,".m3u8")){
  raw,e:=io.ReadAll(io.LimitReader(resp.Body,262145));if e!=nil||len(raw)>262144{http.Error(w,"response limit",502);return}
  if strings.HasSuffix(path,".json"){raw,e=twistCatalog(raw);w.Header().Set("Content-Type","application/json")}else{raw,e=twistPlaylist(raw);w.Header().Set("Content-Type","application/vnd.apple.mpegurl")}
  if e!=nil{http.Error(w,"invalid upstream",502);return}
  w.Header().Set("Content-Length",strconv.Itoa(len(raw)));w.Write(raw);return
 }
 limit:=int64(16*1024*1024);if strings.HasSuffix(path,".mp4"){limit=2*1024*1024*1024}
 if resp.ContentLength>limit{http.Error(w,"response limit",502);return}
 for _,h:=range []string{"Content-Type","Content-Length","Content-Range","Accept-Ranges"}{if v:=resp.Header.Get(h);v!=""{w.Header().Set(h,v)}}
 w.WriteHeader(resp.StatusCode);if r.Method=="GET"||release{io.Copy(w,io.LimitReader(resp.Body,limit))}
}
