# 随仓库的开源字体

| 文件 | 字体 | 许可 | 来源 |
|---|---|---|---|
| `NotoSansSC-Regular.ttf` | 思源黑体 Noto Sans SC Regular（字重 400） | SIL Open Font License 1.1（可商用、可嵌入印刷文件，许可全文见 `OFL.txt`） | [notofonts/noto-cjk](https://github.com/notofonts/noto-cjk)；由仓库里的可变字体 `common/shop/fonts/NotoSansSC.ttf` 用 fontTools `varLib.instancer` 固定到 wght=400 导出 |

用途：#22 文创图案的印刷稿（PDF 子集嵌入）和素材来源表默认用它，不依赖电脑上装了什么字体，也没有系统字体（微软雅黑、黑体等）的商用授权问题。
代码入口：`common/moyi/fonts.py` 的 `find("print")` / `reportlab("print")`。

重新导出：

```bash
pip install fonttools
python -c "from fontTools.ttLib import TTFont; from fontTools.varLib import instancer; \
f = TTFont('common/shop/fonts/NotoSansSC.ttf'); \
instancer.instantiateVariableFont(f, {'wght': 400}, updateFontNames=True).save('fonts/NotoSansSC-Regular.ttf')"
```
