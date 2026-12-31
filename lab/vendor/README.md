# 上游代码与来源
六段原始函数取自本机 openpyxl 3.1.5 安装包，版权归原作者。原样保留 MIT 许可，见 openpyxl-3.1.5/LICENCE.rst。发行元数据的 RECORD 已与本机文件 SHA-256 逐项核对；manifest.json 记录原模块及片段的独立摘要和原文件行号。
 
仅复制从 def 到函数结束的部分，统一换行为 LF；不包含装饰器和其他模块内容。运行所需常量与导入由 TaskProof 包装器补齐。故意引入的回归只存在于任务副本，不代表上游项目存在这些错误。可安装同一版本后运行 python -m lab.upstream --check-installed，核对当前机器中的源码和参考行为。
