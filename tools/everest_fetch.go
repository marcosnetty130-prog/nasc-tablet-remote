package main
import ("context";"crypto/tls";"crypto/x509";"errors";"fmt";"io";"net";"net/http";"net/url";"os";"os/exec";"strings";"regexp";"time")
const base="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/"
const rel="https://github.com/marcosnetty130-prog/nasc-tablet-remote/releases/download/yt-cache-latest/"
var asset=regexp.MustCompile("^nasc-[a-f0-9]{24}\\.mp4$")
func allowed(u *url.URL)bool {
 if u.Scheme!="https"||u.User!=nil||u.Port()!="" {return false}
 switch u.Hostname(){case "raw.githubusercontent.com","github.com","release-assets.githubusercontent.com","objects.githubusercontent.com":return true};return false
}
func main(){if err:=fetch();err!=nil{fmt.Fprintln(os.Stderr,"FETCH_FAILED:",err);os.Exit(1)}}
func fetch()error{
 if len(os.Args)!=4{return errors.New("usage: evergreen-fetch MODE CA_FILE OUTPUT")}
 mode,ca,dst:=os.Args[1],os.Args[2],os.Args[3]
 var src string;var max int64=262144
 switch mode{case "youtube":src=base+"youtube_feed.json";case "channels":src=base+"channels_validated.json";case "movies":src=base+"movies_validated.json";default:if !asset.MatchString(mode){return errors.New("invalid mode")};src=rel+mode;max=8*1024*1024}
 raw,err:=os.ReadFile(ca);if err!=nil{return err};roots:=x509.NewCertPool();if !roots.AppendCertsFromPEM(raw){return errors.New("no trust roots")}
 dns:=[]string{};for _,key:=range []string{"net.dns1","net.dns2","dhcp.wlan0.dns1","dhcp.wlan0.dns2"}{b,_:=exec.Command("/system/bin/getprop",key).Output();v:=strings.TrimSpace(string(b));if net.ParseIP(v)!=nil{dns=append(dns,v)}};if len(dns)==0{return errors.New("Android DNS unavailable")};resolver:=&net.Resolver{PreferGo:true,Dial:func(ctx context.Context,network,address string)(net.Conn,error){var last error;for _,server:=range dns{conn,e:=(&net.Dialer{Timeout:3*time.Second}).DialContext(ctx,network,net.JoinHostPort(server,"53"));if e==nil{return conn,nil};last=e};return nil,last}};dialer:=&net.Dialer{Timeout:6*time.Second,Resolver:resolver};tr:=&http.Transport{Proxy:nil,DialContext:dialer.DialContext,TLSClientConfig:&tls.Config{RootCAs:roots,MinVersion:tls.VersionTLS12},TLSHandshakeTimeout:8*time.Second,ResponseHeaderTimeout:10*time.Second,DisableKeepAlives:true}
 c:=&http.Client{Transport:tr,Timeout:45*time.Second,CheckRedirect:func(r *http.Request,via []*http.Request)error{if len(via)>=5||!allowed(r.URL){return errors.New("redirect rejected")};return nil}}
 req,err:=http.NewRequestWithContext(context.Background(),"GET",src,nil);if err!=nil{return err};req.Header.Set("User-Agent","NASC-Everest-Bridge/1")
 resp,err:=c.Do(req);if err!=nil{if ue,ok:=err.(*url.Error);ok{return fmt.Errorf("HTTPS request failed: %v",ue.Err)};return errors.New("HTTPS request failed")};defer resp.Body.Close();if resp.StatusCode!=200{return fmt.Errorf("HTTP_%d",resp.StatusCode)}
 if resp.ContentLength>max{return errors.New("size limit")}
 f,err:=os.OpenFile(dst+".part",os.O_CREATE|os.O_TRUNC|os.O_WRONLY,0600);if err!=nil{return err};defer os.Remove(dst+".part")
 n,err:=io.Copy(f,io.LimitReader(resp.Body,max+1));if err==nil&&n>max{err=errors.New("size limit")};if err==nil{err=f.Sync()};closeErr:=f.Close();if err!=nil{return err};if closeErr!=nil{return closeErr};if err=os.Rename(dst+".part",dst);err!=nil{return err};fmt.Printf("FETCH_OK %d\n",n);return nil
}
