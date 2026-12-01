"""Lets JARVIS write and run Python — for maths, data, plots, one-off scripts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core.config import Config
from skills.registry import integer, obj, s

_cfg = Config()


def run_python(code: str, timeout: int = 60, purpose: str = "") -> str:
    # `purpose` is only read aloud by the confirmation prompt (jarvis.py).
    """Executes Python in a fresh subprocess so a crash can't take JARVIS down."""
    script = _cfg.data_dir / "_scratch.py"
    script.write_text(code, encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, str(script)], capture_output=True,
                           text=True, timeout=timeout, cwd=str(_cfg.data_dir))
    except subprocess.TimeoutExpired:
        return f"The script ran past {timeout}s and was stopped."
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode == 0:
        return out[:6000] or "Ran cleanly, no output."
    return f"Exited with code {r.returncode}.\n{err[:3000]}"


def calculate(expression: str) -> str:
    """Safe arithmetic, no imports, no names."""
    import ast
    import operator as op

    ops = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul,
           ast.Div: op.truediv, ast.Pow: op.pow, ast.Mod: op.mod,
           ast.FloorDiv: op.floordiv, ast.USub: op.neg, ast.UAdd: op.pos}

    def ev(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.operand))
        raise ValueError("unsupported expression")

    try:
        return str(ev(ast.parse(expression, mode="eval").body))
    except Exception:
        return run_python(f"print({expression})")


def register(reg) -> None:
    reg.add("run_python", "Write and execute Python on this machine. Use for "
            "calculations, data work, charts, file conversions, quick scripts. "
            "Print anything you want to see. The user is asked out loud "
            "before it runs, using `purpose`.",
            obj({"code": s("The Python source to run."),
                 "purpose": s("What this code will do, as a short phrase starting "
                              "with a verb, e.g. 'install the python-docx package' "
                              "or 'build the Word document'. Read aloud when "
                              "asking permission."),
                 "timeout": integer("Seconds before it's killed.")}, ["code", "purpose"]),
            run_python)

    reg.add("calculate", "Evaluate a maths expression exactly.",
            obj({"expression": s("e.g. '(1200*1.18)/3'.")}, ["expression"]),
            calculate)
