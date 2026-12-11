"""회전 표시(180도)가 붙은 클립이 실제로 뒤집혀 있는지 Claude에게 확인한다.

오즈모로 아래를 내려다보며 찍으면 영상은 똑바른데 180도 표시가 잘못 붙는 경우가 있다.
표시를 따른 화면(A)과 무시한 화면(B)을 같이 보여주고 어느 쪽이 똑바른지 고르게 한다.
"""

from __future__ import annotations

import base64
import json
import subprocess
import tempfile
from pathlib import Path

from .config import load_settings
from .llm import client
from .media import ClipInfo

SCHEMA = {
    "type": "object",
    "properties": {
        "upright": {"type": "string", "enum": ["A", "B", "모름"]},
        "reason": {"type": "string"},
    },
    "required": ["upright", "reason"],
    "additionalProperties": False,
}

PROMPT = (
    "같은 영상 프레임을 두 방향으로 보여줍니다. A와 B는 서로 180도 돌린 관계입니다. "
    "음식 영상에서 어느 쪽이 실제로 똑바른 방향인지 골라 주세요. "
    "근거: 그릇에 담긴 밥·국물은 위로 솟거나 수평이어야 하고, 손과 수저는 보통 화면 아래쪽에서 들어오며, "
    "글씨는 바르게 읽혀야 하고, 천장·조명은 위에 있습니다. 위에서 내려다본 장면이라 판단이 어려우면 '모름'을 고르세요."
)


def _frame(path: Path, t: float, out: Path, noautorotate: bool) -> None:
    cmd = ["ffmpeg", "-y", "-v", "error"] + (["-noautorotate"] if noautorotate else [])
    cmd += ["-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(out)]
    subprocess.run(cmd, check=True)


def _img(path: Path) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(path.read_bytes()).decode()}}


def flag_is_wrong(clip: ClipInfo) -> tuple[bool, str]:
    """180도 표시를 무시해야 하면 True."""
    content: list[dict] = [{"type": "text", "text": PROMPT}]
    with tempfile.TemporaryDirectory() as tmp:
        for k, ratio in enumerate((0.3, 0.7)):
            t = clip.duration * ratio
            a, b = Path(tmp) / f"a{k}.jpg", Path(tmp) / f"b{k}.jpg"
            _frame(clip.path, t, a, noautorotate=False)
            _frame(clip.path, t, b, noautorotate=True)
            content += [{"type": "text", "text": f"[{t:.1f}초] A"}, _img(a),
                        {"type": "text", "text": f"[{t:.1f}초] B"}, _img(b)]
        response = client().beta.messages.create(
            model=load_settings().model,
            max_tokens=4000,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": content}],
        )
    if response.stop_reason in {"refusal", "max_tokens"}:
        return False, "판단 실패, 표시대로 둠"
    result = json.loads(next(b.text for b in response.content if b.type == "text"))
    return result["upright"] == "B", result["reason"]
