"""CLS features at the final FFN. Caching is exact because only its output matrix changes."""
from hashlib import sha256
import json

import numpy as np
import onnx
import onnxruntime as ort
from onnx import helper, numpy_helper, TensorProto
from tokenizers import Tokenizer

WEIGHT_HASH = "5e5619f7cca7380b824d329c157dba10bee7cc00d0c139e82fdb7906051b8e4f"
TOKEN_HASH = "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839"
PREFIX = "为这个句子生成表示以用于检索相关文章："
MATRIX = "onnx::MatMul_1680"
NORM = "encoder.layer.11.output.LayerNorm."
EXPOSE = [("/encoder/layer.11/intermediate/intermediate_act_fn/Mul_1_output_0", 3072),
          ("/encoder/layer.11/output/Add_output_0", 768)]


def checksum(path):
    with path.open("rb") as src:
        digest = sha256()
        for chunk in iter(lambda: src.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def session(path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def tokenizer(folder):
    path = folder/"tokenizer.json"
    if checksum(path) != TOKEN_HASH:
        raise ValueError("Unexpected BGE tokenizer")
    t = Tokenizer.from_file(str(path))
    return t.compile() if hasattr(t, "compile") else t


def encode(sess, tok, texts, taps=False):
    ids = [tok.encode(s).ids for s in texts]
    order = sorted(range(len(ids)), key=lambda i: len(ids[i]))
    outputs = [np.empty((len(ids), d), np.float32) for d in ([3072, 768] if taps else [768])]
    names = [n for n, _ in EXPOSE] if taps else ["last_hidden_state"]
    for start in range(0, len(ids), 16):
        batch = order[start:start+16]
        size = min(512, max(len(ids[i]) for i in batch))
        x = np.zeros((len(batch), size), np.int64)
        for j, i in enumerate(batch):
            seq = ids[i][:size]
            x[j, :len(seq)] = seq
            x[j, len(seq)-1] = 102
        res = sess.run(names, dict(input_ids=x, attention_mask=(x != 0).astype(np.int64),
                                   token_type_ids=np.zeros_like(x)))
        for arr, hidden in zip(outputs, res):
            arr[batch] = hidden[:, 0]
    return outputs


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)


class Features:
    def __init__(self, folder, out):
        self.model = folder/"weights.onnx"
        self.tok = tokenizer(folder)
        if checksum(self.model) != WEIGHT_HASH:
            raise ValueError("Expected Xenova/bge-base-zh-v1.5 FP32, revision 71e50dc")
        self.out = out
        self.cache = out/"features"
        self.cache.mkdir(parents=True, exist_ok=True)
        graph = onnx.load(self.model)
        weights = {i.name: i for i in graph.graph.initializer}
        self.norm = tuple(numpy_helper.to_array(weights[NORM+k]).copy() for k in ("weight", "bias"))
        for name, d in EXPOSE:
            graph.graph.output.append(helper.make_tensor_value_info(name, TensorProto.FLOAT,
                                                                    ["batch_size", "sequence_length", d]))
        path = self.cache/"features.onnx"
        onnx.save(graph, path)
        del graph, weights
        self.sess = session(path)

    def get(self, texts):
        key = sha256(json.dumps([WEIGHT_HASH, TOKEN_HASH, texts]).encode()).hexdigest()
        file = self.cache/(key+".npz")
        if not file.exists():
            print("Encoding", len(texts), "texts", flush=True)
            x, z = encode(self.sess, self.tok, texts, True)
            np.savez(file, x=x, z=z)
        with np.load(file, allow_pickle=False) as saved:
            return saved["x"], saved["z"]

    def export(self, a, b):
        graph = onnx.load(self.model)
        target = next(i for i in graph.graph.initializer if i.name == MATRIX)
        target.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(target) + a @ b, MATRIX))
        path = self.out/"furniture.onnx"
        onnx.save(graph, path)
        onnx.checker.check_model(str(path))
        return path
