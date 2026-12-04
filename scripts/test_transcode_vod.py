import tempfile,unittest,subprocess,shutil
from pathlib import Path
import transcode_vod as t
class TestTranscode(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires ffmpeg/ffprobe")
    def test_real_conversion(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);src=p/"input.mkv";out=p/"output.mp4"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-f","lavfi","-i","testsrc2=size=1280x720:rate=25","-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","2","-c:v","libx264","-profile:v","high","-c:a","ac3","-metadata:s:a:0","language=por",str(src)],check=True,timeout=30)
            d=t.ffprobe(src);a=next(s for s in d["streams"] if s["codec_type"]=="audio")
            t.encode(src,out,a["index"],remote=False,timeout=60)
            self.assertGreater(t.verify(out,float(d["format"]["duration"])),1.5)
if __name__=="__main__":unittest.main()
