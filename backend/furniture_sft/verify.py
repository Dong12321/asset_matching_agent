"""Independent CPU checks for the feature cache and reloaded adapter."""
import json
from pathlib import Path
import sys
import torch
from .__main__ import Router
from .data import splits
from .schema import Example


@torch.no_grad()
def verify(root):
    router=Router(root)
    net=router.net
    _,dev,test=splits()
    cache=net.features(dev,root)
    a,b=router.delta["A"],router.delta["B"]
    err=0.
    for i in (0,2,5,13,26):
        row=dev[i]
        prompt=net.tok.encode(row.prompt()).ids
        ids=torch.tensor([net.prefix[0].tolist()+prompt+cache["y"][i,:4].tolist()])
        for tuned in [False,True]:
            hook=None
            expected=cache["h"][i]
            if tuned:
                expected=expected+(cache["x"][i]@a)@b
                hook=net.target.register_forward_hook(lambda module,args,value:value+(args[0]@a)@b)
            try:
                actual=net.net(ids,use_cache=False).last_hidden_state[0,-5:]
            finally:
                if hook:
                    hook.remove()
            predicted=net.net.norm(expected)
            cosine=torch.nn.functional.cosine_similarity(predicted,actual,dim=1).min().item()
            err=max(err,abs(1-cosine))
            if cosine<.9999:
                raise AssertionError(f"Prefix or teacher alignment failed: {cosine}")
    subset=test[:24]
    changed=[Example(t.text,"聊无无无",t.history) for t in subset]
    expected=json.loads((root/"tuned.json").read_text("utf8"))[:len(subset)]
    if net.generate(changed,router.delta)!=expected:
        raise AssertionError("Predictions changed with dummy targets")
    print("Verified five padded teacher sequences, base and tuned. Max cosine error",err)
    print("Reloaded adapter, first 24 predictions unchanged with dummy targets.")
    for text,history in [("沙发不想要皮的了",""),("地毯也跟上。","沙发换成奶油风，客厅就按这个调子。"),
                         ("看看客厅沙发是什么材质",""),("不要换东西，直接出一张客厅效果图","")]:
        print(text,router.predict(text,history))


if __name__=="__main__":
    verify(Path(sys.argv[1]))
