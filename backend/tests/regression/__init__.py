"""regression 测试占位 (K-001 ~ K-004).

每个卡点 1 个文件, 修复前全部 skip + reason, 修好后改实现去 skip.

跑法:
    pytest -m regression -v tests/regression/

修好后:
    - 把 @pytest.mark.skip 改成 @pytest.mark.xfail (过渡期)
    - 实现测完后删 xfail, 改成正式 test
"""
from __future__ import annotations

# 全部由子模块的 conftest / 各自的 test 文件提供
