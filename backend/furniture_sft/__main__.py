"""Read-only CLI. Outputs a suggestion, never an executable tool invocation."""
import argparse
import json
from pathlib import Path

from safetensors.torch import load_file
from .model import Qwen, sha
from .schema import Example, parse


class Router:
    def __init__(self,root,base=False):
        self.delta=None
        if not base:
            run=json.loads((root/"run.json").read_text("utf8"))
            path=root/"adapter.safetensors"
            if sha(path)!=run["adapter_sha"]:
                raise ValueError("Adapter checksum mismatch")
            self.delta=load_file(path)
        self.net=Qwen(root/"model")

    def predict(self,text,history=""):
        if not text.strip():
            raise ValueError("Empty user turn")
        prompt=Example(text,"聊无无无",history)
        code=self.net.generate([prompt],self.delta)[0]
        return {"proposal_only":True,**parse(code)}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--base",action="store_true",help="Use unmodified checkpoint")
    p.add_argument("--history",default="")
    p.add_argument("--text",required=True)
    args=p.parse_args()
    router=Router(args.root,args.base)
    print(json.dumps(router.predict(args.text,args.history),ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
