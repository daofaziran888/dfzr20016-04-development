"""人工复核领域服务：低置信度预测转人工判定，修正结果回流到分类反馈训练。

复核单在预测转人工时生成，并把当时生效的完整一组门槛（最低置信度 + 前两名分差）、
门槛发布回执编号和分流结果固定记录在案。接单人接手时凭此回查门槛；后续运营再发布
新门槛不会改写这张复核单，也不会因此重新派发复核单。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class HumanReviewService(BaseModuleService):
    MODULE = "human_review"
    ENTITY = "复核记录"
    OPERATION_TERM = "提交复核"
    ACTION_HOLD = None
    LIST_FIELDS = ["原预测分类", "人工判定", "修正原因", "复核人", "登记编号", "负责人", "生效版本",
                   "门槛回执编号", "最低置信度", "前两名分差", "分流结果", "人工复核状态", "备注说明"]
    REQUIRED_FIELDS = ["原预测分类", "人工判定", "修正原因"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {
        "接手复核": "待确认",
        "提交复核": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """重写 run_action，将本模块修改与跨模块反馈分开。"""
        with store.edit(self.MODULE):
            entry, msg = self._run_action_core(entry_id, action)
        if entry and action == "提交复核" and entry.get("人工判定") != entry.get("原预测分类"):
            self._feedback_to_label_training(entry)
        return entry, msg

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        return self._run_action_core(entry_id, action)

    def _review_gate_snapshot(self, entry: dict[str, Any]) -> dict[str, Any]:
        """读取复核单当初记录的完整一组门槛；不回读当前生效值。"""
        return {
            "门槛回执编号": entry.get("门槛回执编号") or entry.get("门槛回执"),
            "最低置信度": entry.get("最低置信度"),
            "前两名分差": entry.get("前两名分差"),
            "判停分数": entry.get("判停分数"),
            "备选分数": entry.get("备选分数"),
            "分流结果": entry.get("分流结果") or "转人工复核",
        }

    def _run_action_core(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不在可执行范围内"

        if action == "接手复核":
            from app.services.threshold import ThresholdService
            gate_ref = entry.get("门槛回执编号") or entry.get("门槛回执")
            receipt = ThresholdService().get_gate_receipt(gate_ref) if gate_ref else None
            if gate_ref and receipt is None:
                return None, f"复核单关联的门槛回执 {gate_ref} 不存在，无法核对"
            if not gate_ref:
                # 历史复核单没有回执时，接手即补登当时生效的一组门槛，仍不重新派单。
                current = ThresholdService().get_effective_gate()
                entry["门槛回执编号"] = current.get("回执编号")
                entry["门槛回执"] = current.get("回执编号")
                entry["最低置信度"] = entry.get("最低置信度", current["最低置信度"])
                entry["前两名分差"] = entry.get("前两名分差", current["前两名分差"])
                entry["门槛来源"] = "接手补登"
            entry["人工复核状态"] = "已接手"
            entry["接手人"] = entry.get("接手人") or entry.get("负责人", "系统")
            entry["接手时间"] = entry.get("接手时间") or datetime.now(
                timezone.utc).strftime("%Y-%m-%d %H:%M")
            entry["status"] = "待确认"
            entry["pending"] = False
            entry["abnormal"] = False
            ref = entry.get("门槛回执编号") or "既有默认门槛"
            return entry, (
                f"{self.ENTITY}已接手，按门槛回执 {ref} 继续处理"
            )

        if action == "提交复核":
            if entry.get("人工判定") != entry.get("原预测分类"):
                entry["abnormal"] = True
            else:
                entry["abnormal"] = False
            entry["复核人"] = entry.get("复核人") or entry.get("负责人", "系统")
            entry["人工复核状态"] = "已完成"
            entry["status"] = "已确认"
            entry["pending"] = False
            return entry, f"{self.ENTITY}已{action}"

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def get_ticket_detail(self, entry_id: int) -> dict[str, Any] | None:
        """复核页读取：复核单固定门槛、原始分流、原回执内容与按新回执重新判停的结果。"""
        from app.services.threshold import ThresholdService

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        threshold = ThresholdService()
        gate_ref = entry.get("门槛回执编号") or entry.get("门槛回执")
        original_receipt = threshold.get_gate_snapshot(gate_ref) if gate_ref else None
        recorded = self._review_gate_snapshot(entry)

        rejudge = None
        if entry.get("判停分数") not in (None, "") and entry.get("备选分数") not in (None, ""):
            try:
                rejudge = threshold.judge_scores(entry.get("判停分数"), entry.get("备选分数"))
            except (ValueError, TypeError):
                rejudge = None

        return {
            "复核单": entry,
            "关联咨询": entry.get("关联咨询"),
            "关联预测": entry.get("关联预测"),
            "原门槛回执": original_receipt,
            "复核单记录的门槛": recorded,
            "当前生效门槛": threshold.get_effective_gate(),
            "重新判停": rejudge,
            "人工复核状态": entry.get("人工复核状态") or "待接手",
            "已接手": entry.get("人工复核状态") == "已接手",
        }

    def _feedback_to_label_training(self, review: dict[str, Any]) -> None:
        """复核修正结果回流到标注工具（在 edit 上下文外）。"""
        with store.edit("label_tool"):
            label_rows = store.rows("label_tool")
            label_id = max((int(row.get("id", 0)) for row in label_rows), default=0) + 1
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            label_rows.append({
                "id": label_id,
                "原始文本": review.get("修正原因", ""),
                "标注类别": review.get("人工判定", ""),
                "标注人员": review.get("复核人", "系统反馈"),
                "标注日期": now,
                "登记编号": f"LABE-{label_id:04d}",
                "负责人": review.get("负责人", ""),
                "生效版本": review.get("生效版本", "v1.0"),
                "备注说明": f"来源：复核修正 HUMA-{review['id']:04d}",
                "status": "草稿",
                "pending": True,
                "abnormal": False,
            })