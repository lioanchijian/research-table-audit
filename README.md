# 科研汇总表逐格核账

一份可由 Agent 调用、也可在本机直接运行的清洗工具。它将每个源测量格与规则、换算过程、最终去向关联。原始输入保持只读，输出应指向新目录。使用 Python 3.9 以上的标准库，运行时无需联网。所有样例都是为测试编写的虚构数据。

## 先看一个比例换算

在本目录执行以下命令。重跑时把 demo 换成新的目录名。

    python -B table.py wide.csv wide.json demo
    python verify.py demo/audit
    python check.py

样例的第 1 条记录来自组别 0007 的 T0。规则规定小数点写作逗号，比例转百分数乘 100。源串 0,125 经换算成为 12.500 %。第 2、3 条记录有相同的组别和时间，组别尾空格由别名表显式消除。两条记录分别存成百分数和比例，统一单位后才判重。第 4 条的 -999,0 通过字典匹配数值型缺失码，保留同一行的真实样本量 0。

预期控制台示例

    Verified: 16 source cells, 8 kept, 2 metrics

| 文件 | 用于核对 |
|---|---|
| demo/source.snapshot、manifest.json | 原始字节、来源名、记录数和 SHA256 |
| demo/lineage.jsonl | 每格原始业务键、规范键、原记录 ID、JSON 空值标记 |
| demo/audit/cells.csv、rules.json | 进入数值引擎的所有格和规则快照 |
| demo/audit/ledger.csv | 原值与单位、规范数、乘数与偏移、候选值、质控、动作、代表格及规则依据 |
| demo/audit/clean.csv | 每个可用键和指标保留一个值，适合回连，隔离项不在此表 |
| demo/audit/quality.json | 总体和各指标的计数、空白率、变更数、冲突组、运行环境及文件摘要 |

## 换成自己的字典

复制 wide.json 并按数据字典重写配置。layout.table 用稳定表名，keys 包含能区分观察的所有字段，id 是用于定位的原记录编号列。记录序号从 1 开始，指解析后的逻辑记录。aliases 只做确切匹配。每个 measurements 项提供 value 列以及 metric 和 unit。常量用 metric、unit，随行变化用 metric_column、unit_column。源单位缺报时切勿按常见量纲推测。

- CSV 默认 utf-8-sig，编码可用 encoding 指定，分隔符用 delimiter 指定。TSV 使用 JSON 转义的制表符。歧义文件先检查往返解码。JSON 用 format 设为 json，path 给出到对象列表的键或索引数组。布尔及嵌套字段需先展开，JSON null 在谱系文件保留标志。数字的原始写法可回查快照。
- metrics 按指标和统计量独立配置。ref 指向规则来源。目标值等于源数乘 scale 再加 offset。units 的键是允许的源单位，值为 [scale, offset]。使用十进制字符串。单位去首尾空格、做 NFC、统一微符号并保留大小写。decimal 默认小数点，可显式设为逗号。默认不处理千位分隔符。
- codes 先按去首尾空格的字符串匹配。仅在字典允许等值表示时启用 numeric_codes。未定义的空白、删失符号和解析失败分别记录。min、max 在目标尺度检查，open_min、open_max 可排除端点，integer 要求整数，allowed 限定值集。规则缺失或未知单位不产生可用值。
- 若已事先展开，可用 `python audit.py cells.csv rules.json trial` 再用 `python verify.py trial`。列顺序见 cells.csv，source 必须唯一，key 用可逆复合键。未经允许不要把不同统计量或批次合并。

## 核对与维护

keep、duplicate、hold、conflict 四类动作互斥。问题按原因分别计数，不能简单相加。raw_blank_rate 只统计原值空白，按具体工单另算包括特殊码的缺失率。changed_kept 包含格式变化，converted_kept 只算非恒等换算。清洗引擎用 Decimal，复核器另用有理数逆算、重建有效子集、逐项重算摘要。复核器检查数值引擎的产物，不能判定字典本身、来源定位或研究设计是否正确。仍须从原件抽核，最终交付遵循实际工单。

更新映射或规则时保留旧版、依据和输入摘要，新增一条覆盖变更的测试，再跑 check.py。出现损坏文件、字段缺失、权限错误或重复定位时先纠正来源或路径，换新目录执行。小数计算精度设为 100 位，超限不精确计算会中止。按内存规模处理单张表。含人类受试者信息的数据应保留在获准环境内。请按字符串安全读取原始 CSV，避免电子表格自动执行公式或更改编号。
