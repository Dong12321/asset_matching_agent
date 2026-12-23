"""Qwen2.5 CPU inference. Only the last MLP down_proj gets a LoRA update."""
import hashlib
import sys
import json
import os
from pathlib import Path
import time

os.environ["HF_HUB_OFFLINE"]="1"
os.environ["USE_TF"]="0"
os.environ["USE_FLAX"]="0"
import torch
from safetensors.torch import save_file, load_file
from tokenizers import Tokenizer
from transformers import DynamicCache
from transformers.models.qwen2.modeling_qwen2 import Qwen2Model
from .schema import PREFIX,SLOTS

HASHES={
    "model.safetensors":"fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe",
    "tokenizer.json":"c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
    "config.json":"18e18afcaccafade98daf13a54092927904649e1dd4eba8299ab717d5d94ff45",
}


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src,"sha256").hexdigest()


def validate(folder):
    for file,expected in HASHES.items():
        if sha(folder/file)!=expected:
            raise ValueError("Unexpected Qwen checkpoint file "+file)


class Qwen:
    @torch.no_grad()
    def __init__(self,folder):
        validate(folder)
        self.tok=Tokenizer.from_file(str(folder/"tokenizer.json"))
        self.options=[torch.tensor([self.one(k) for k in slot]) for slot in SLOTS]
        self.stop=self.one("<|im_end|>")
        self.net=Qwen2Model.from_pretrained(str(folder),local_files_only=True,use_safetensors=True,
                torch_dtype=torch.float32,attn_implementation="sdpa").eval().requires_grad_(False)
        if not self.net.config.tie_word_embeddings:
            raise ValueError("Expected tied Qwen weights")
        self.head=self.net.embed_tokens.weight
        self.target=self.net.layers[-1].mlp.down_proj
        self.prefix=torch.tensor([self.tok.encode(PREFIX).ids])
        self.kv=self.net(self.prefix,use_cache=True).past_key_values.to_legacy_cache()
        print("Frozen Qwen ready",tuple(self.head.shape),file=sys.stderr,flush=True)

    def one(self,text):
        ids=self.tok.encode(text).ids
        if len(ids)!=1:
            raise ValueError(text)
        return ids[0]

    def cache(self,n):
        return DynamicCache.from_legacy_cache(tuple(
            (k.expand(n,-1,-1,-1),v.expand(n,-1,-1,-1)) for k,v in self.kv))

    def inputs(self,rows,teacher):
        seq=[]
        for row in rows:
            if any(tag in row.text+row.history for tag in ("<|","|>")):
                raise ValueError("Control token in input")
            x=self.tok.encode(row.prompt()).ids
            if len(x)>256:
                raise ValueError("Input exceeds experiment limit")
            if teacher:
                x.extend(self.one(k) for k in row.code)
            seq.append(x)
        width=max(map(len,seq))
        x=torch.tensor([[0]*(width-len(s))+s for s in seq])
        mask=torch.tensor([[1]*self.prefix.size(1)+[0]*(width-len(s))+[1]*len(s) for s in seq])
        return x,mask

    @torch.no_grad()
    def features(self,rows,folder):
        # Full-vocabulary teacher forcing. Supervise only the four response tokens and EOS.
        fingerprint=hashlib.sha256(json.dumps([HASHES,PREFIX,[(r.prompt(),r.code) for r in rows]]).encode()).hexdigest()
        file=folder/(fingerprint+".safetensors")
        if file.exists():
            return load_file(file)
        n=len(rows)
        out=dict(x=torch.empty(n,5,self.target.in_features),h=torch.empty(n,5,self.target.out_features),
                 y=torch.tensor([[self.one(k) for k in row.code]+[self.stop] for row in rows]))
        order=sorted(range(n),key=lambda j:len(self.tok.encode(rows[j].prompt()).ids))
        start=time.perf_counter()
        for i in range(0,n,24):
            idx=order[i:i+24]
            x,mask=self.inputs([rows[j] for j in idx],True)
            def capture_x(module,args):
                out["x"][idx]=args[0][:,-5:]
            def capture_h(module,args):
                out["h"][idx]=args[0][:,-5:]
            taps=[self.target.register_forward_pre_hook(capture_x),self.net.norm.register_forward_pre_hook(capture_h)]
            try:
                self.net(x,attention_mask=mask,position_ids=(mask.cumsum(-1)-1)[:,-x.size(1):],
                         past_key_values=self.cache(len(idx)),use_cache=True)
            finally:
                for tap in taps:
                    tap.remove()
            if i%96==0 or i+24>=n:
                print("prefill",min(i+24,n),"/",n,round(time.perf_counter()-start,2),"s",flush=True)
        save_file(out,file)
        return out

    @torch.no_grad()
    def generate(self,rows,delta=None):
        # Each step only sees the prompt and the previous model choices, never gold labels.
        answers=[]
        tap=None
        if delta is not None:
            a,b=delta["A"],delta["B"]
            tap=self.target.register_forward_hook(lambda module,args,value:value+(args[0]@a)@b)
        try:
            for start in range(0,len(rows),24):
                batch=rows[start:start+24]
                x,mask=self.inputs(batch,False)
                cache=self.cache(len(batch))
                codes=[""]*len(batch)
                for labels,allowed in zip(SLOTS,self.options):
                    out=self.net(x,attention_mask=mask,position_ids=(mask.cumsum(-1)-1)[:,-x.size(1):],
                                 past_key_values=cache,use_cache=True)
                    logits=out.last_hidden_state[:,-1]@self.head[allowed].T
                    best=logits.argmax(-1)
                    codes=[c+list(labels)[j] for c,j in zip(codes,best.tolist())]
                    x=allowed[best].unsqueeze(-1)
                    mask=torch.cat((mask,torch.ones_like(x)),1)
                answers.extend(codes)
        finally:
            if tap is not None:
                tap.remove()
        return answers


if __name__=="__main__":
    from .data import splits
    root=Path(sys.argv[1])
    train,dev,test=splits()
    net=Qwen(root/"model")
    for rows in (dev,train):
        net.features(rows,root)
