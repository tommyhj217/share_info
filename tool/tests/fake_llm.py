"""가짜 LLM 서버: Anthropic Messages 와 OpenAI Chat Completions 스트리밍. 요청은 log 폴더에 그대로 남긴다."""
import json, sys, os, itertools, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
LOG=sys.argv[2]; os.makedirs(LOG,exist_ok=True); n=itertools.count(1)
def plan(text):
    """마지막 사용자 글의 [[tool:이름 json]] 을 순서대로 부르고 끝나면 글로 답한다."""
    return re.findall(r"\[\[tool:([\w\-]+) (\{.*?\})\]\]", text)
def reply(text, i):
    """마지막 답. 요청에 [[say 글]] 이 있으면 그 글로 답한다."""
    if "프로젝트 위키에 남을 정리가" in text:                      # 훅이 부탁한 글. 잘 따르는 모델을 흉내 낸다
        return "한 일: FAKE 부탁받고 정리함\n정한 것: FAKE 파일을 셋으로 나눈다\n이유: FAKE 한 파일이 길어서\n남은 일: FAKE 큰 자료로 보기"
    m = re.search(r"\[\[say (.*?)\]\]", text, re.S)
    return m[1] if m else f"가짜 답 {i}: 끝났습니다."
def wish(d):
    """요청에 도구 부르기가 없으면 훅이 넣은 '나눌 요구' 에서 찾는다."""
    def walk(x):
        if isinstance(x,str): yield x
        elif isinstance(x,(list,dict)):
            for y in (x if isinstance(x,list) else x.values()): yield from walk(y)
    return next((s.split("## 나눌 요구",1)[1] for s in walk([d.get("system"),d["messages"]]) if "## 나눌 요구" in s),"")
class H(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*a): pass
    def do_HEAD(self): self.send_response(200); self.send_header("content-length","0"); self.end_headers()
    def do_GET(self):
        b=json.dumps({"data":[{"id":"fake","object":"model"}]}).encode(); self.send_response(200); self.send_header("content-type","application/json"); self.send_header("content-length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def sse(self,items):
        out="".join(items).encode(); self.send_response(200); self.send_header("content-type","text/event-stream"); self.send_header("content-length",str(len(out))); self.end_headers(); self.wfile.write(out)
    def do_POST(self):
        body=self.rfile.read(int(self.headers.get("content-length",0))); d=json.loads(body or b"{}"); i=next(n)
        json.dump({"path":self.path,"body":d},open(f"{LOG}/{i:03d}.json","w"),ensure_ascii=False,indent=1)
        if "count_tokens" in self.path:
            b=b'{"input_tokens":10}'; self.send_response(200); self.send_header("content-type","application/json"); self.send_header("content-length",str(len(b))); self.end_headers(); self.wfile.write(b); return
        if "/messages" in self.path: return self.anth(d,i)
        return self.oai(d,i)
    def anth(self,d,i):
        # 도구 결과가 아닌 마지막 사용자 글 뒤로 끝난 호출 수를 센다
        msgs=d["messages"]; last=0; txt=""
        for k,m in enumerate(msgs):
            if m["role"]!="user": continue
            c=m["content"]; c=[{"type":"text","text":c}] if isinstance(c,str) else c
            t=" ".join(x.get("text","") for x in c if x["type"]=="text")
            if "[[" in t or not any(x["type"]=="tool_result" for x in c): last,txt=k,t
        done=sum(1 for m in msgs[last+1:] if m["role"]=="assistant" and not isinstance(m["content"],str) for x in m["content"] if x["type"]=="tool_use")
        calls=plan(txt) or plan(wish(d)); ev=lambda t,x: f"event: {t}\ndata: {json.dumps({'type':t,**x},ensure_ascii=False)}\n\n"
        o=[ev("message_start",{"message":{"id":f"msg_{i}","type":"message","role":"assistant","model":d.get("model"),"content":[],"stop_reason":None,"stop_sequence":None,"usage":{"input_tokens":10,"output_tokens":1}}})]
        if done<len(calls) and d.get("tools"):
            name,arg=calls[done]
            o+=[ev("content_block_start",{"index":0,"content_block":{"type":"tool_use","id":f"toolu_{i}","name":name,"input":{}}}),ev("content_block_delta",{"index":0,"delta":{"type":"input_json_delta","partial_json":arg}})]; stop="tool_use"
        else:
            o+=[ev("content_block_start",{"index":0,"content_block":{"type":"text","text":""}}),ev("content_block_delta",{"index":0,"delta":{"type":"text_delta","text":reply(txt,i)}})]; stop="end_turn"
        o+=[ev("content_block_stop",{"index":0}),ev("message_delta",{"delta":{"stop_reason":stop,"stop_sequence":None},"usage":{"output_tokens":5}}),ev("message_stop",{})]
        self.sse(o)
    def oai(self,d,i):
        msgs=d.get("messages",[]); last=0; txt=""
        for k,m in enumerate(msgs):
            if m["role"]=="user":
                c=m["content"]; t=c if isinstance(c,str) else " ".join(x.get("text","") for x in c)
                if txt and "share-info 가 넣은 글입니다" in t: continue      # pi 는 작업 이력을 사용자 글 뒤에 따로 넣는다
                last,txt=k,t
        done=sum(len(m.get("tool_calls") or []) for m in msgs[last+1:] if m["role"]=="assistant"); calls=plan(txt) or plan(wish(d))
        ch=lambda delta,fin=None: "data: "+json.dumps({"id":f"c{i}","object":"chat.completion.chunk","created":1,"model":"fake","choices":[{"index":0,"delta":delta,"finish_reason":fin}]},ensure_ascii=False)+"\n\n"
        if done<len(calls) and d.get("tools"):
            name,arg=calls[done]
            o=[ch({"role":"assistant","content":None,"tool_calls":[{"index":0,"id":f"call_{i}",**({"type":"custom","custom":{"name":name,"input":json.loads(arg)["input"]}} if name=="apply_patch" else {"type":"function","function":{"name":name,"arguments":arg}})}]}),ch({},"tool_calls")]
        else: o=[ch({"role":"assistant","content":reply(txt,i)}),ch({},"stop")]
        o+=["data: "+json.dumps({"id":f"c{i}","object":"chat.completion.chunk","created":1,"model":"fake","choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}})+"\n\n","data: [DONE]\n\n"]
        self.sse(o)
ThreadingHTTPServer(("127.0.0.1",int(sys.argv[1])),H).serve_forever()
