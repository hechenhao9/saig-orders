# 中文语音合成模型（页面朗读用）

| 文件 | 来源 | 说明 |
|---|---|---|
| `model-steps-3.onnx`、`lexicon.txt`、`tokens.txt`、`*.fst` | [matcha-icefall-zh-baker](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)（k2-fsa / icefall 训练并导出） | Matcha-TTS 声学模型，标贝中文标准女声音库（10000 句，单人女声）训练 |
| `vocos-22khz-univ.onnx` | [vocos-22khz-univ](https://github.com/k2-fsa/sherpa-onnx/releases/tag/vocoder-models) | Vocos 声码器（MIT） |

- 推理：[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0），本机 CPU，一句话约 0.3 秒，不联网。
- 许可：模型代码 Apache-2.0；训练数据为[标贝中文标准女声音库](https://www.data-baker.com/open_source.html)，**仅限非商业用途**。本仓库用于比赛演示；商用请换成自有授权的声音。
- 论文：Mehta S. et al. Matcha-TTS: A fast TTS architecture with conditional flow matching. ICASSP 2024；Siuzdak H. Vocos. ICLR 2024.
