"""写文件前确认输出路径不是输入文件，防止检查工具盖掉标书原件。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional, Union

PathLike = Optional[Union[str, Path]]


def same_file(left: Path, right: Path) -> bool:
    """相对路径、大小写写法、符号链接和硬链接指向同一文件时都算相同。"""
    try:
        return os.path.samefile(left, right)
    except OSError:  # 有一方还不存在
        return left.resolve() == right.resolve()


def ensure_safe_outputs(outputs: Iterable[PathLike], inputs: Iterable[PathLike]) -> None:
    """输出和输入相同，或两个输出相同，就抛 ValueError。None 和空值忽略。"""
    targets = [Path(path) for path in outputs if path]
    sources = [Path(path) for path in inputs if path]
    for index, target in enumerate(targets):
        for source in sources:
            if same_file(target, source):
                raise ValueError(f"输出路径和输入文件相同，会盖掉原件，请换一个输出路径：{target}")
        if any(same_file(target, other) for other in targets[:index]):
            raise ValueError(f"两个输出路径相同，后写的会盖掉先写的：{target}")
