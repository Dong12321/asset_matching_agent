# 家具中文检索实验

用同品类商品练习 BGE 微调。给定用户描述和品类，模型返回最相关的五件家具。整个过程在本机 CPU 执行，不需要数据库、在线模型或 GPU。

## 这次实验看到了什么

新写的 36 道口语题中，首位正确从 31 道升到 33 道，前五仍为 35 道。原来的 48 个检索任务按表内风格和描述推断一起判分时，前五命中从 45 个降到 40 个。脚本选回原模型，微调模型留作对照。比如绿色布艺沙发从前十之外升到第一位，皮沙发从第一位掉出前十。

| 固定候选库 | 原模型 Hit@5 | 微调 Hit@5 | 原模型 MRR@10 | 微调 MRR@10 |
|---|---:|---:|---:|---:|
| 验证集 | 171/184 | 178/184 | 0.8514 | 0.8926 |
| 新增口语题 | 35/36 | 35/36 | 0.8991 | 0.9352 |
| 原任务，含风格推断 | 45/48 | 40/48 | 0.9097 | 0.7617 |
| 原任务，仅按表内风格判分 | 27/48 | 26/48 | 0.4757 | 0.4566 |

最后两行使用相同的商品向量和任务。仅按表内风格判分时，有 18 个任务没有符合要求的商品。任务事先给出品类，多个子任务可能来自同一轮对话。口语题来自目录编写，结果不代表真实用户偏好。未评测图像、户型尺寸或最终搭配。

## 准备

在 backend 目录下使用独立 Python 3.12 环境。以下示例使用 PowerShell，路径可以自行调整。

```powershell
python -m pip install -r furniture_bge/requirements.txt
python -m unittest furniture_bge.test_pipeline
python -m furniture_bge.practice data/practice-only
```

最后一条命令只生成 16 件练习家具和 OBJ、MTL 压缩包。尺寸表使用毫米，OBJ 使用米，Y 轴朝上。导入时将同名 MTL 和 OBJ 放在一起。它们是程序生成的简单几何体，不能当作供应商原件。完整实验会单独检查练习库是否覆盖缺项。

完整实验另需准备以下本地文件。

- 在 data/materials 下放置有权使用的资产标签json.zip 和资产标注结果表.xlsx。目录中每种文件各保留一份。表内通过 json_filename 与 level3_folder 关联 zip 的 json_data 记录。原始资产、私有目录和模型权重不入库。
- 将 [Xenova 的 BGE-base-zh-v1.5 FP32 ONNX](https://huggingface.co/Xenova/bge-base-zh-v1.5/blob/71e50dc531959f9e04ebf190ea25b00261a0a186/onnx/model.onnx) 保存为 data/model/weights.onnx，将 [BAAI 分词器](https://huggingface.co/BAAI/bge-base-zh-v1.5/blob/f03589ceff5aac7111bd60cfc7d497ca17ecac65/tokenizer.json) 保存为 data/model/tokenizer.json。程序校验两者 SHA-256。需预留约 2 GB 输出空间。

## 训练、评测和试搜

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
python -m furniture_bge --model data/model --materials data/materials --out data/bge-run
python -m furniture_bge --out data/bge-run --search sofa "有没有皮的沙发，不要布套"
python -m furniture_bge --out data/bge-run --candidate --search sofa "沙发要绿色布面的"
python -m furniture_bge --out data/bge-run --practice --search desk "想找侘寂风的书桌"
```

训练时可加 `--install-metadata`，写入本地演示用的 data/local-demo/archive-metadata.json。重启本地演示后，从同一份归档读取风格和尺寸。表内风格优先，未核实的推断另存，归档哈希不匹配时忽略补充文件。要停用补充数据可移走该文件。网页的检索引擎不受实验中的模型选择影响。

## 怎样读结果

1. [目录处理](catalog.py) 只合并同名文件和目录，重复行里互相矛盾的字段留空。商品 ID 沿用本地映射。颜色、主材和描述中出现的木种可提供原木风提示，无法证明实际材质。
2. [构造训练题](tasks.py) 按品类隔离。五类用于训练，两类选轮次，九类只作测试。对每道训练题保留全部标签正例，用原模型检索五个同品类困难负例。每轮随机取一个正例，避免把其他合格商品作为负例。标签可能不完整，疑似误标可查 triples.jsonl。
3. [微调](lora.py) 冻结前面的计算，训练最后一层 FFN 输出矩阵的秩 16 更新。查询和商品共享参数，使用余弦相似度、温度 0.04 的对比损失和 Adam。12 轮中按验证集 MRR@10 最高选择，一次训练仅更新 61,440 个参数。
4. [导出与验证](encoder.py) 将低秩更新合并到 ONNX，重建索引并比较全部商品向量。adapter.npz 是增量，furniture.onnx 是合并后模型，base.onnx 是原模型。不要混用两组索引。
5. [验收](review.py) 记录每道题首次合格商品的排名。查看输出目录里的评测报告.md、regressions.json、epochs.json、practice-coverage.json。任一组丢失原本前五命中的题或降低 MRR@10，实验默认保留原模型。再次训练请换输出目录以便对照。已用于改进的测试题应转为回归题，下一轮另设新盲测。
