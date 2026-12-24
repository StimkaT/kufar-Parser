"""Isolated OCR process. Length-prefixed images on stdin, result lines on stdout."""
import sys,json,io,os
from contextlib import redirect_stdout

def serve():
    import psutil
    from PIL import Image,ImageOps
    proc=psutil.Process()
    if os.name=='nt':proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    import cv2
    cv2.setNumThreads(1)
    psutil.cpu_percent()
    engine=None
    for header in sys.stdin.buffer:
        size,cpu,free=map(int,header.split())
        raw=sys.stdin.buffer.read(size)
        try:
            if psutil.cpu_percent(0.25)>cpu or psutil.virtual_memory().available<free*2**20:
                yield {'pause':True}
                continue
            if engine is None:
                from rapidocr import RapidOCR,LangRec,OCRVersion,ModelType
                engine=RapidOCR(params={'Rec.model_type':ModelType.MOBILE,'Rec.lang_type':LangRec.CYRILLIC,'Rec.ocr_version':OCRVersion.PPOCRV5,'EngineConfig.onnxruntime.intra_op_num_threads':2,'EngineConfig.onnxruntime.inter_op_num_threads':1})
            with Image.open(io.BytesIO(raw)) as src:
                if src.width*src.height>45000000:raise ValueError('image dimensions')
                im=ImageOps.exif_transpose(src).convert('RGB')
            r=engine(im)
            lines=[]
            for text,score,box in zip(r.txts or (),r.scores or (),r.boxes if r.boxes is not None else ()):
                x,y=box.min(axis=0)
                a,b=box.max(axis=0)
                lines.append(dict(text=text[:250],score=round(float(score),3),
                    box=[round(float(i),5) for i in (x/im.width,y/im.height,(a-x)/im.width,(b-y)/im.height)]))
            yield dict(lines=lines[:500])
        except Exception as exc:
            yield dict(error=type(exc).__name__)

if __name__=='__main__':
    out=sys.stdout
    with redirect_stdout(sys.stderr):
        for result in serve():
            print(json.dumps(result),file=out,flush=True)
