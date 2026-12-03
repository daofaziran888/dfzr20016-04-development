"""阈值配置领域服务：管理意图预测置信度阈值、SLA时效限制等动态可调参数，配置变更影响分类精度和流程路由。

置信门槛（最低置信度 + 前两名分差）必须作为一组原子发布：一次发布生成一份不可变的
“门槛发布回执”，预测与人工复核都记录当时实际使用的回执编号和完整数值，便于回查。
"""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 没有发布过门槛、也没有单独配置过参数时，沿用产品既有的默认门槛。
DEFAULT_MIN_CONFIDENCE = 0.55
DEFAULT_CONFIDENCE_MARGIN = 0.05

GATE_RECORD_TYPE = "门槛发布回执"
GATE_PARAM_NAME = "confidence_gate"
GATE_PARAM_ALIASES = {
    GATE_PARAM_NAME,
    "confidence_pair",
    "confidence_threshold",
    "gate",
    "threshold_gate",
    "置信门槛",
    "门槛",
    "门槛发布",
    "置信度门槛",
}

MIN_KEYS = (
    "最低置信度",
    "最低置信度门槛",
    "min_confidence",
    "minimum_confidence",
    "minConfidence",
    "min_score",
    "最低分数",
)
MARGIN_KEYS = (
    "前两名分差",
    "前两名分数差",
    "confidence_margin",
    "score_margin",
    "top2_margin",
    "runner_up_margin",
    "margin",
    "分差",
)


def _to_float(value: Any) -> float:
    """把接口里的数值或数字字符串转成 float；无法转换时抛出 ValueError。"""
    if isinstance(value, bool):
        raise ValueError("布尔值不是阈值")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("，", ",")
    if text.endswith("%"):
        return float(text[:-1].strip()) / 100
    if not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", text):
        raise ValueError("不是数值")
    return float(text)


def _in_unit_range(value: float) -> bool:
    return 0 <= value <= 1


def _pair_key(min_confidence: float, confidence_margin: float) -> str:
    """用稳定的小数形式表示一组门槛，作为重复发布的幂等键。"""
    return f"{round(float(min_confidence), 9):.9f}|{round(float(confidence_margin), 9):.9f}"


def _field(value: Any, keys: tuple[str, ...]) -> Any:
    """按候选字段名读取第一个非空值。"""
    for key in keys:
        item = value.get(key) if isinstance(value, dict) else None
        if item is not None and str(item).strip() != "":
            return item
    return None


class ThresholdService(BaseModuleService):
    MODULE = "threshold"
    ENTITY = "配置参数"
    OPERATION_TERM = "更新阈值"
    ACTION_HOLD = None
    LIST_FIELDS = ["参数名称", "当前阈值", "生效时间", "调整原因", "登记编号", "负责人", "生效版本",
                   "最低置信度", "前两名分差", "门槛回执编号", "备注说明"]
    REQUIRED_FIELDS = ["参数名称", "当前阈值", "生效时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "更新阈值": "已确认",
        "发布门槛": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    VALID_PARAMS = ["min_confidence", "confidence_margin", "sla_first_response", "sla_resolution",
                    "max_batch_size", "quality_sample_rate"]

    # ------------------------------------------------------------------ 查询

    @staticmethod
    def _is_gate_row(row: dict[str, Any]) -> bool:
        return row.get("记录类型") == GATE_RECORD_TYPE

    @staticmethod
    def _receipt_no(row: dict[str, Any]) -> str | None:
        return row.get("回执编号") or row.get("登记编号")

    def _active_gate_receipt(self) -> dict[str, Any] | None:
        """返回当前生效的门槛发布回执；没有发布过门槛时返回 None。"""
        rows = store.rows(self.MODULE)
        receipts = [
            row for row in rows
            if self._is_gate_row(row) and row.get("status") == "已确认"
        ]
        if not receipts:
            return None
        active = next((row for row in receipts if row.get("当前生效")), None)
        if active is not None:
            return active
        # 兼容早期没有“当前生效”标记的数据：最新的已确认回执视为生效。
        return max(receipts, key=lambda row: int(row.get("id", 0)))

    def _receipt_pair(self, row: dict[str, Any]) -> tuple[float, float] | None:
        try:
            return (
                _to_float(row.get("最低置信度")),
                _to_float(row.get("前两名分差")),
            )
        except (ValueError, TypeError):
            return None

    def get_gate_receipt(self, reference: Any) -> dict[str, Any] | None:
        """按回执编号、登记编号或记录 id 查找一份门槛发布回执。"""
        text = str(reference).strip()
        for row in store.rows(self.MODULE):
            if not self._is_gate_row(row):
                continue
            if text in {str(row.get("回执编号")), str(row.get("登记编号")), str(row.get("id"))}:
                return row
        return None

    def get_gate_snapshot(self, reference: Any) -> dict[str, Any] | None:
        """取回一份门槛回执的完整一组数值，供复核页回查。

        同时返回中英文键名，方便调用方直接核对 min_confidence / confidence_margin。
        """
        receipt = self.get_gate_receipt(reference)
        if receipt is None:
            return None
        pair = self._receipt_pair(receipt) or (None, None)
        return {
            "回执编号": self._receipt_no(receipt),
            "receipt_no": self._receipt_no(receipt),
            "登记编号": receipt.get("登记编号"),
            "生效版本": receipt.get("生效版本"),
            "生效时间": receipt.get("生效时间"),
            "status": receipt.get("status"),
            "当前生效": bool(receipt.get("当前生效")),
            "记录类型": GATE_RECORD_TYPE,
            "最低置信度": pair[0],
            "前两名分差": pair[1],
            "min_confidence": pair[0],
            "confidence_margin": pair[1],
            "完整一组": {"最低置信度": pair[0], "前两名分差": pair[1]},
            "thresholds": {"min_confidence": pair[0], "confidence_margin": pair[1]},
        }

    # 兼容不同调用方的命名习惯，语义均为成组发布 / 读取完整一组门槛。
    def publish_confidence_gate(
        self, values: dict[str, Any] | None = None, **kwargs: Any
    ) -> tuple[dict[str, Any] | None, list[str]]:
        return self.publish_gate(values, **kwargs)


    def judge_scores(
        self, best_score: Any, runner_up_score: Any, gate: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """用一组完整门槛判定给定候选分数是否仍需转人工，返回可回查的判停结果。"""
        from app.services.intent_predict import evaluate_confidence

        gate = gate or self.get_effective_gate()
        # 兼容 get_gate_snapshot / get_effective_gate 的返回结构。
        pair = gate.get("完整一组") or gate.get("thresholds") or gate
        best = _to_float(best_score)
        runner = _to_float(runner_up_score)
        min_conf = float(pair.get("最低置信度", pair.get("min_confidence")))
        margin = float(pair.get("前两名分差", pair.get("confidence_margin")))
        certain = evaluate_confidence(best, runner, min_conf, margin)
        return {
            "门槛回执": gate.get("回执编号") or gate.get("receipt_no"),
            "门槛回执编号": gate.get("回执编号") or gate.get("receipt_no"),
            "门槛来源": gate.get("来源"),
            "完整一组": {"最低置信度": min_conf, "前两名分差": margin},
            "min_confidence": min_conf,
            "confidence_margin": margin,
            "最低置信度": min_conf,
            "前两名分差": margin,
            "候选分数": best,
            "备选分数": runner,
            "分差": round(best - runner, 6),
            "自动分流": certain,
            "需人工复核": not certain,
            "分流结果": "自动分流" if certain else "转人工复核",
        }

    def list_gate_receipts(self) -> list[dict[str, Any]]:
        return [row for row in store.rows(self.MODULE) if self._is_gate_row(row)]

    def _legacy_effective(self, param_name: str) -> float | None:
        """读取单独配置的已确认参数，冲突时取最新一条（id 最大）。"""
        candidates: list[tuple[int, float]] = []
        for row in store.rows(self.MODULE):
            if self._is_gate_row(row):
                continue
            if row.get("参数名称") == param_name and row.get("status") == "已确认":
                try:
                    candidates.append((int(row.get("id", 0)), _to_float(row.get("当前阈值"))))
                except (ValueError, TypeError):
                    continue
        if not candidates:
            return None
        return max(candidates, key=lambda item: item[0])[1]

    def get_effective_gate(self) -> dict[str, Any]:
        """返回当前生效的完整一组门槛。

        只要有已发布回执，就严格从同一份回执读取最低置信度和前两名分差，避免把
        不同版本的两项数值拼在一起。没有任何回执时退回单项既有配置和产品默认值。
        """
        receipt = self._active_gate_receipt()
        if receipt is not None:
            pair = self._receipt_pair(receipt) or (
                DEFAULT_MIN_CONFIDENCE, DEFAULT_CONFIDENCE_MARGIN)
            return {
                "来源": "门槛发布回执",
                "回执编号": self._receipt_no(receipt),
                "登记编号": receipt.get("登记编号"),
                "生效版本": receipt.get("生效版本"),
                "生效时间": receipt.get("生效时间"),
                "最低置信度": pair[0],
                "前两名分差": pair[1],
                "min_confidence": pair[0],
                "confidence_margin": pair[1],
                "完整一组": {
                    "最低置信度": pair[0],
                    "前两名分差": pair[1],
                },
            }

        min_conf = self._legacy_effective("min_confidence")
        margin = self._legacy_effective("confidence_margin")
        configured = min_conf is not None or margin is not None
        min_conf = DEFAULT_MIN_CONFIDENCE if min_conf is None else min_conf
        margin = DEFAULT_CONFIDENCE_MARGIN if margin is None else margin
        return {
            "来源": "既有配置" if configured else "既有默认值",
            "回执编号": None,
            "登记编号": None,
            "生效版本": None,
            "生效时间": None,
            "最低置信度": min_conf,
            "前两名分差": margin,
            "min_confidence": min_conf,
            "confidence_margin": margin,
            "完整一组": {
                "最低置信度": min_conf,
                "前两名分差": margin,
            },
        }

    def get_effective_threshold(self, param_name: str) -> float | None:
        """获取当前已确认参数的有效阈值值。

        门槛类参数优先从当前生效回执读取；若从未发布过门槛，则沿用单独配置值，
        没配置过时返回 None（保持原有工作台语义）。
        """
        receipt = self._active_gate_receipt()
        if receipt is not None:
            pair = self._receipt_pair(receipt)
            if pair is not None:
                if param_name in ("min_confidence", "最低置信度"):
                    return pair[0]
                if param_name in ("confidence_margin", "前两名分差"):
                    return pair[1]
        if param_name in ("min_confidence", "最低置信度"):
            return self._legacy_effective("min_confidence")
        if param_name in ("confidence_margin", "前两名分差"):
            return self._legacy_effective("confidence_margin")
        return self._legacy_effective(param_name)

    def get_all_thresholds(self) -> dict[str, Any]:
        """获取所有当前有效的参数阈值。"""
        thresholds: dict[str, Any] = {}
        for param in self.VALID_PARAMS:
            if param in ("min_confidence", "confidence_margin"):
                continue
            value = self._legacy_effective(param)
            if value is not None:
                thresholds[param] = value
        receipt = self._active_gate_receipt()
        if receipt is not None:
            pair = self._receipt_pair(receipt)
            if pair is not None:
                thresholds["min_confidence"] = pair[0]
                thresholds["confidence_margin"] = pair[1]
        else:
            for param in ("min_confidence", "confidence_margin"):
                value = self._legacy_effective(param)
                if value is not None:
                    thresholds[param] = value
        return thresholds

    # ------------------------------------------------------------ 登记与发布

    def _extract_gate_values(self, values: dict[str, Any]) -> tuple[Any, Any]:
        """从多种接口写法中提取两项门槛原始值（可能为 None）。"""
        if isinstance(values.get("values"), dict):
            nested = dict(values)
            merged = dict(nested.pop("values"))
            merged.update({k: v for k, v in nested.items() if v is not None})
            values = merged

        min_value = _field(values, MIN_KEYS)
        margin_value = _field(values, MARGIN_KEYS)

        # 兼容“参数名称 + 当前阈值”的逐项写法。
        param = str(values.get("参数名称") or "").strip()
        raw = values.get("当前阈值")
        if raw is not None and str(raw).strip() != "":
            if param == "min_confidence" and min_value is None:
                min_value = raw
            elif param == "confidence_margin" and margin_value is None:
                margin_value = raw
            elif param in GATE_PARAM_ALIASES:
                parts = re.split(r"[/,，|]", str(raw))
                if len(parts) >= 2:
                    min_value = min_value if min_value is not None else parts[0].strip()
                    margin_value = margin_value if margin_value is not None else parts[1].strip()

        # 兼容一次提交里的 “门槛” 嵌套对象。
        gate = values.get("门槛") or values.get("gate_values")
        if isinstance(gate, dict):
            min_value = min_value if min_value is not None else _field(gate, MIN_KEYS)
            margin_value = margin_value if margin_value is not None else _field(gate, MARGIN_KEYS)
        return min_value, margin_value

    def _resolve_gate_values(
        self, values: dict[str, Any]
    ) -> tuple[float, float, list[str], bool]:
        """解析并校验一组门槛；任一项非法时整组不生效。

        只提供一项时，另一项沿用当前生效值；从未配置过则沿用产品既有默认值。
        """
        raw_min, raw_margin = self._extract_gate_values(values)
        errors: list[str] = []
        parsed: dict[str, float] = {}
        for raw, field, label in (
            (raw_min, "min", "最低置信度"),
            (raw_margin, "margin", "前两名分差"),
        ):
            if raw is None:
                continue
            try:
                value = _to_float(raw)
            except (ValueError, TypeError):
                errors.append(f"{label}需为 0 到 1 之间的数值")
                continue
            if not _in_unit_range(value):
                errors.append(f"{label}需在 0 到 1 范围内")
                continue
            parsed[field] = value
        if errors:
            return 0.0, 0.0, errors, False

        current = self.get_effective_gate()
        min_conf = parsed.get("min", float(current["最低置信度"]))
        margin = parsed.get("margin", float(current["前两名分差"]))
        partial = len(parsed) == 1
        return min_conf, margin, [], partial

    def _activate_receipt(self, receipt: dict[str, Any], rows: list[dict[str, Any]]) -> None:
        for row in rows:
            if self._is_gate_row(row):
                row["当前生效"] = row.get("id") == receipt.get("id")

    def _find_receipt_by_pair(
        self, min_conf: float, margin: float
    ) -> dict[str, Any] | None:
        key = _pair_key(min_conf, margin)
        for row in store.rows(self.MODULE):
            if not self._is_gate_row(row) or row.get("status") != "已确认":
                continue
            pair = self._receipt_pair(row)
            if pair is None:
                continue
            if _pair_key(*pair) == key:
                return row
        return None

    def _next_receipt_seq(self, rows: list[dict[str, Any]]) -> int:
        highest = 0
        for row in rows:
            if not self._is_gate_row(row):
                continue
            for ref in (row.get("回执编号"), row.get("登记编号")):
                match = re.fullmatch(r"GATE-(\d+)", str(ref))
                if match:
                    highest = max(highest, int(match.group(1)))
        return highest + 1

    def _publish_gate_locked(
        self,
        values: dict[str, Any],
        existing_row: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, list[str], str]:
        min_conf, margin, errors, _partial = self._resolve_gate_values(values)
        if errors:
            # 整组不生效：连草稿也不确认，原有生效门槛保持不变。
            return None, errors, "；".join(errors)

        rows = store.rows(self.MODULE)
        existing = self._find_receipt_by_pair(min_conf, margin)
        if existing is not None:
            self._activate_receipt(existing, rows)
            if existing_row is not None and existing_row.get("id") != existing.get("id"):
                existing_row["status"] = "已撤回"
                existing_row["pending"] = False
                existing_row["已合并到回执"] = self._receipt_no(existing)
            return (
                existing,
                [],
                f"该组门槛已经发布，沿用回执 {self._receipt_no(existing)}",
            )

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        seq = self._next_receipt_seq(rows)
        receipt_no = str(values.get("回执编号") or "").strip() or f"GATE-{seq:04d}"
        reason = str(values.get("调整原因") or values.get("reason") or "").strip()
        owner = str(values.get("负责人") or values.get("owner") or "").strip()
        version = str(values.get("生效版本") or "").strip() or f"gate-v{seq}"
        note = str(values.get("备注说明") or "").strip()
        if not note:
            note = reason or "置信门槛成组发布"

        if existing_row is not None:
            row = existing_row
            row_id = row.get("id")
        else:
            row_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            row = {"id": row_id}
            rows.append(row)

        row.update({
            "记录类型": GATE_RECORD_TYPE,
            "参数名称": GATE_PARAM_NAME,
            "当前阈值": f"{min_conf} / {margin}",
            "最低置信度": min_conf,
            "前两名分差": margin,
            "生效时间": str(values.get("生效时间") or "").strip() or now,
            "调整原因": reason,
            "登记编号": receipt_no,
            "回执编号": receipt_no,
            "负责人": owner,
            "生效版本": version,
            "备注说明": note,
            "内容指纹": _pair_key(min_conf, margin),
            "版本序号": seq,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
        })
        self._activate_receipt(row, rows)
        return row, [], (
            f"门槛已发布：最低置信度 {min_conf}，前两名分差 {margin}，回执 {receipt_no}"
        )

    def publish_gate(
        self, values: dict[str, Any] | None = None, **kwargs: Any
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """成组发布最低置信度与前两名分差，返回 (回执, 错误列表)。

        重复提交完全相同的一组只会返回同一份生效回执，不会产生第二份回执。
        """
        payload: dict[str, Any] = dict(values or {})
        for key, value in kwargs.items():
            if value is not None:
                payload[key] = value
        active = store.active.get()
        if active is not None and active[1] == self.MODULE:
            entry, errors, _message = self._publish_gate_locked(payload)
            return entry, errors
        with store.edit(self.MODULE):
            entry, errors, _message = self._publish_gate_locked(payload)
        return entry, errors

    def publish_gate_message(self, values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        """同 publish_gate，但返回可直接展示的提示语。"""
        values = dict(values or {})
        active = store.active.get()
        if active is not None and active[1] == self.MODULE:
            entry, errors, message = self._publish_gate_locked(values)
            return entry, ("；".join(errors) if errors else message)
        with store.edit(self.MODULE):
            entry, errors, message = self._publish_gate_locked(values)
        return entry, ("；".join(errors) if errors else message)

    # ------------------------------------------------------------ 通用登记/动作

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        param_name = str(values.get("参数名称", ""))
        is_gate = param_name in GATE_PARAM_ALIASES

        if is_gate:
            # 成组草稿不要求“当前阈值”和“生效时间”两个旧字段。
            missing = [f for f in missing if f not in ("当前阈值", "生效时间")]
        if missing:
            return None, missing

        if not is_gate and param_name not in self.VALID_PARAMS:
            return None, [f"参数名称需为: {', '.join(self.VALID_PARAMS)}"]

        if is_gate:
            # 成组草稿可以只登记一部分；缺的一项按当前生效值或既有默认值补齐，
            # 但已提交的任一项越界时整组不落库。
            _min_conf, _margin, errors, _partial = self._resolve_gate_values(values)
            if errors:
                return None, errors

            rows = store.rows(self.MODULE)
            entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
            entry.update({field: values.get(field) for field in self.LIST_FIELDS})
            entry["记录类型"] = GATE_RECORD_TYPE
            entry["参数名称"] = GATE_PARAM_NAME
            entry["最低置信度"] = _min_conf
            entry["前两名分差"] = _margin
            entry["当前阈值"] = entry.get("当前阈值") or f"{_min_conf} / {_margin}"
            entry["生效时间"] = entry.get("生效时间") or datetime.now(
                timezone.utc).strftime("%Y-%m-%d %H:%M")
            entry["登记编号"] = entry.get("登记编号") or ""
            entry["回执编号"] = ""
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = True
            entry["abnormal"] = False
            rows.append(entry)
            return entry, []

        try:
            numeric = _to_float(values.get("当前阈值", 0))
        except (ValueError, TypeError):
            return None, ["当前阈值需为数值"]
        if param_name in ("min_confidence", "confidence_margin") and not _in_unit_range(numeric):
            return None, ["当前阈值需在 0 到 1 范围内" if param_name == "min_confidence"
                          else "当前阈值需在 0 到 1 范围内"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["生效时间"] = entry.get("生效时间") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        entry["登记编号"] = entry.get("登记编号") or f"THRE-{entry['id']:04d}"
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不在可执行范围内"

        if action == "发布门槛" or (action == "更新阈值" and self._is_gate_row(entry)):
            values = {
                "最低置信度": entry.get("最低置信度"),
                "前两名分差": entry.get("前两名分差"),
                "调整原因": entry.get("调整原因"),
                "负责人": entry.get("负责人"),
                "生效版本": entry.get("生效版本"),
                "备注说明": entry.get("备注说明"),
            }
            receipt, errors, message = self._publish_gate_locked(values, existing_row=entry)
            if errors:
                return None, "；".join(errors)
            return receipt, message

        if action == "更新阈值":
            # 先撤回同参数名的其他已确认配置；门槛回执不受单项参数更新影响。
            param_name = entry.get("参数名称", "")
            for row in store.rows(self.MODULE):
                if (row.get("id") != entry_id
                        and not self._is_gate_row(row)
                        and row.get("参数名称") == param_name
                        and row.get("status") == "已确认"):
                    row["status"] = "已撤回"
                    row["pending"] = False

            entry["生效时间"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            entry["status"] = "已确认"
            entry["pending"] = False
            return entry, f"{self.ENTITY}「{param_name}」已更新为{entry.get('当前阈值')}"

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
