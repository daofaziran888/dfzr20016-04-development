"""Tests for intent classification pipeline: inquiry -> intent_predict -> human_review -> feedback loop."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def isolated_store():
    """Use a temporary sqlite database, reimport app modules."""
    with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as tf:
        db_path = tf.name
    os.environ["WORKBENCH_DB"] = db_path
    for mod in [k for k in list(sys.modules) if k.startswith("app")]:
        del sys.modules[mod]
    yield
    try:
        os.unlink(db_path)
    except OSError:
        pass
    triage = os.path.join(os.path.dirname(db_path), "triage.sqlite3")
    try:
        os.unlink(triage)
    except OSError:
        pass


def _seed_row(module: str, **fields):
    """Append a row to a module, persisting via edit context."""
    from app.store import store
    with store.edit(module):
        rows = store.rows(module)
        nid = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {"id": nid, "pending": False, "abnormal": False}
        entry.update(fields)
        rows.append(entry)
    return nid


class TestTFIDFClassification:

    def test_predict_with_matching_keywords(self, isolated_store):
        from app.services.intent_predict import IntentPredictService
        _seed_row("category", 类别名称="播放体验", 关键词集="播放,视频,音频,卡顿,缓冲,字幕",
                  优先级="1", 启用状态="已启用", status="已确认", 登记编号="CATE-S01",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频播放卡顿", 所属类别="播放体验", 匹配权重="1.0",
                  status="已确认", 登记编号="KW01", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="音频断断续续", 所属类别="播放体验", 匹配权重="1.0",
                  status="已确认", 登记编号="KW02", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="字幕不同步", 所属类别="播放体验", 匹配权重="1.0",
                  status="已确认", 登记编号="KW03", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频缓冲", 所属类别="播放体验", 匹配权重="1.0",
                  status="已确认", 登记编号="KW04", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="min_confidence", 当前阈值="0.10", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="TH01",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="confidence_margin", 当前阈值="0.03", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="TH02",
                  负责人="t", 生效版本="v1", 备注说明="")
        svc = IntentPredictService()
        result = svc.predict_intent("视频播放时画面一直卡顿")
        assert result["预测分类"] is not None, f"Got: {result}"
        assert not result.get("需人工复核", True)

    def test_low_confidence_triggers_review(self, isolated_store):
        from app.services.intent_predict import IntentPredictService
        _seed_row("category", 类别名称="播放体验", 关键词集="播放,视频", 启用状态="已启用",
                  status="已确认", 优先级="1", 登记编号="C01", 负责人="t",
                  生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频播放", 所属类别="播放体验", status="已确认",
                  匹配权重="1.0", 登记编号="K01", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="min_confidence", 当前阈值="0.80", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="T01",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="confidence_margin", 当前阈值="0.50", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="T02",
                  负责人="t", 生效版本="v1", 备注说明="")
        svc = IntentPredictService()
        result = svc.predict_intent("今天心情不好怎么办")
        assert result.get("需人工复核", True) or result["置信度分数"] < 0.3

    def test_tokenize_chinese_bigram(self):
        from app.services.intent_predict import _tokenize
        tokens = _tokenize("视频播放")
        assert any(k in tokens for k in ("视频", "播放", "频播"))

    def test_tokenize_english_words(self):
        from app.services.intent_predict import _tokenize
        tokens = _tokenize("hello world video")
        assert tokens["hello"] > 0

    def test_compute_model_stats_returns_dict(self, isolated_store):
        from app.services.intent_predict import IntentPredictService
        stats = IntentPredictService().compute_model_stats()
        for k in ("total_predictions", "accuracy", "review_ratio"):
            assert k in stats


class TestInquiryService:

    def test_create_inquiry_auto_predicts(self, isolated_store):
        from app.services.inquiry import InquiryService
        from app.store import store
        _seed_row("category", 类别名称="播放体验", 关键词集="播放,视频,卡顿", 启用状态="已启用",
                  status="已确认", 优先级="1", 登记编号="C02", 负责人="t",
                  生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频播放", 所属类别="播放体验", status="已确认",
                  匹配权重="2.0", 登记编号="K02", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="min_confidence", 当前阈值="0.05", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="T03",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("threshold", 参数名称="confidence_margin", 当前阈值="0.01", status="已确认",
                  生效时间="2026-11-29", 调整原因="test", 登记编号="T04",
                  负责人="t", 生效版本="v1", 备注说明="")
        svc = InquiryService()
        entry, missing = svc.create_entry({
            "用户编号": "USR-001", "咨询内容": "视频播放一直卡顿怎么办",
            "咨询渠道": "在线客服", "负责人": "测试员",
        })
        assert not missing
        assert entry is not None
        preds = [r for r in store.rows("intent_predict")
                 if r.get("原始咨询") == "视频播放一直卡顿怎么办"]
        assert len(preds) > 0


class TestHumanReviewService:

    def test_submit_review_creates_label_data(self, isolated_store):
        from app.services.human_review import HumanReviewService
        from app.store import store
        _seed_row("human_review", id=999, 原预测分类="播放体验", 人工判定="内容检索",
                  修正原因="关键字不匹配", 复核人="tester", 登记编号="HUMA-0001",
                  负责人="tester", 生效版本="v1", 备注说明="",
                  status="草稿", pending=True, abnormal=False)
        svc = HumanReviewService()
        entry, msg = svc.run_action(999, "提交复核")
        assert entry is not None
        assert entry["status"] == "已确认"
        labels = [r for r in store.rows("label_tool") if "HUMA-0" in str(r.get("备注说明", ""))]
        assert len(labels) > 0


class TestCategoryService:

    def test_enable_category(self, isolated_store):
        from app.services.category import CategoryService
        from app.store import store
        with store.edit("category"):
            rows = store.rows("category")
            rows.append({"id": 99, "类别名称": "支付退款", "关键词集": "退款,支付",
                         "优先级": "2", "启用状态": "未启用",
                         "登记编号": "CATE-0099", "负责人": "t",
                         "生效版本": "v1", "备注说明": "",
                         "status": "草稿", "pending": True, "abnormal": False})
        svc = CategoryService()
        entry = store.find("category", 99)
        assert entry["启用状态"] == "未启用"
        updated, msg = svc.run_action(99, "启用类别")
        assert updated["启用状态"] == "已启用"
        assert updated["status"] == "已确认"


class TestKeywordLibService:

    def test_add_keyword(self, isolated_store):
        from app.services.keyword_lib import KeywordLibService
        svc = KeywordLibService()
        entry, missing = svc.create_entry({
            "关键词": "退款进度很慢", "所属类别": "支付退款", "匹配权重": "2.0",
        })
        assert not missing

    def test_get_category_keywords(self, isolated_store):
        from app.services.keyword_lib import KeywordLibService
        _seed_row("keyword_lib", 关键词="退款慢", 所属类别="支付退款", 匹配权重="1.0",
                  status="已确认", 登记编号="K03", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="没收到退款", 所属类别="支付退款", 匹配权重="1.5",
                  status="已确认", 登记编号="K04", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频卡", 所属类别="播放体验", status="已确认",
                  匹配权重="1.0", 登记编号="K05", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        keywords = KeywordLibService().get_category_keywords("支付退款")
        assert len(keywords) >= 2


class TestSimilarCaseService:

    def test_find_similar_cases(self, isolated_store):
        from app.services.similar_case import SimilarCaseService
        _seed_row("inquiry", id=100, 用户编号="U100", 咨询内容="视频播放时出现卡顿和花屏",
                  咨询渠道="在线客服", 登记时间="2026-11-29", 登记编号="INQU-0100",
                  负责人="t", 生效版本="v1", 备注说明="",
                  status="已确认", pending=False, abnormal=False)
        results = SimilarCaseService().find_similar("视频播放时出现卡顿和花屏", top_k=3)
        assert len(results) > 0


class TestFeedbackService:

    def test_create_feedback_invalid_type(self, isolated_store):
        from app.services.feedback import FeedbackService
        entry, missing = FeedbackService().create_entry({
            "关联咨询": "INQU-0001", "反馈类型": "invalid_type", "反馈日期": "2026-11-29",
        })
        assert missing

    def test_handle_feedback_creates_review(self, isolated_store):
        from app.services.feedback import FeedbackService
        from app.store import store
        svc = FeedbackService()
        entry, missing = svc.create_entry({
            "关联咨询": "INQU-0001", "反馈类型": "分类错误", "反馈日期": "2026-11-29",
        })
        assert not missing
        updated, msg = svc.run_action(entry["id"], "受理反馈")
        assert updated["处理状态"] == "已处理"
        reviews = [r for r in store.rows("human_review") if "FEED" in str(r.get("备注说明", ""))]
        assert len(reviews) > 0


class TestRoutingService:

    def test_route_to_agent(self, isolated_store):
        from app.services.routing import RoutingService
        _seed_row("routing", id=1, 意图类别="播放体验", 目标坐席="张三", 转接条件="intent match",
                  优先级="10", 登记编号="ROUT-0001", 负责人="t", 生效版本="v1",
                  备注说明="", status="已确认", pending=False, abnormal=False)
        route = RoutingService().route_to_agent("播放体验")
        assert route is not None
        assert route["目标坐席"] == "张三"


class TestModelStatsService:

    def test_compute_current_stats(self, isolated_store):
        from app.services.model_stats import ModelStatsService
        stats = ModelStatsService().compute_current_stats()
        assert "total_predictions" in stats


class TestBatchLoadService:

    def test_create_batch_load(self, isolated_store):
        from app.services.batch_load import BatchLoadService
        entry, missing = BatchLoadService().create_entry({
            "数据来源": "关键词CSV导入", "导入数量": "100", "导入日期": "2026-11-29",
        })
        assert not missing
        assert entry["导入数量"] == 100

    def test_confirm_import_keywords(self, isolated_store):
        from app.services.batch_load import BatchLoadService
        svc = BatchLoadService()
        entry, missing = svc.create_entry({
            "数据来源": "关键词CSV导入", "导入数量": "5", "导入日期": "2026-11-29",
        })
        assert not missing
        updated, msg = svc.run_action(entry["id"], "确认导入")
        assert updated["status"] == "已确认"


class TestAgentService:

    def test_create_agent_invalid_status(self, isolated_store):
        from app.services.agent import AgentService
        entry, missing = AgentService().create_entry({
            "坐席姓名": "李四", "技能组": "技术支持", "在线状态": "invalid",
        })
        assert missing

    def test_create_valid_agent(self, isolated_store):
        from app.services.agent import AgentService
        entry, missing = AgentService().create_entry({
            "坐席姓名": "李四", "技能组": "技术支持", "在线状态": "在线",
        })
        assert not missing


class TestEscalationService:

    def test_create_escalation(self, isolated_store):
        from app.services.escalation import EscalationService
        entry, missing = EscalationService().create_entry({
            "咨询编号": "INQU-0001", "升级原因": "SLA超时",
            "当前处理": "处理中", "拟处理人": "高级经理",
        })
        assert not missing
        assert entry["abnormal"] is True


class TestTemplateReplyService:

    def test_enable_template(self, isolated_store):
        from app.services.template_reply import TemplateReplyService
        svc = TemplateReplyService()
        entry, missing = svc.create_entry({
            "模板名称": "视频播放回复", "适用类别": "播放体验", "话术内容": "请提供日志...",
        })
        assert not missing
        updated, msg = svc.run_action(entry["id"], "启用模板")
        assert updated["审核状态"] == "已启用"


class TestSlaService:

    def test_create_sla_overtime_detection(self, isolated_store):
        from app.services.sla import SlaService
        entry, missing = SlaService().create_entry({
            "咨询编号": "INQU-0001", "首次响应": "45分钟超时", "解决时长": "2小时",
        })
        assert not missing

    def test_mark_overtime_creates_escalation(self, isolated_store):
        from app.services.sla import SlaService
        from app.store import store
        svc = SlaService()
        entry, missing = svc.create_entry({
            "咨询编号": "INQU-0050", "首次响应": "30分钟内", "解决时长": "1小时",
        })
        assert not missing
        updated, msg = svc.run_action(entry["id"], "标记超时")
        assert updated["是否超时"] == "是"
        escs = [r for r in store.rows("escalation") if "SLA超时" in str(r.get("升级原因", ""))]
        assert len(escs) > 0

    def test_get_overtime_stats(self, isolated_store):
        from app.services.sla import SlaService
        stats = SlaService().get_overtime_stats()
        assert "total" in stats


class TestQualityService:

    def test_create_quality_check(self, isolated_store):
        from app.services.quality import QualityService
        entry, missing = QualityService().create_entry({
            "被检咨询": "INQU-0001", "质检标准": "话术规范", "抽检评分": "85",
        })
        assert not missing

    def test_low_score_abnormal(self, isolated_store):
        from app.services.quality import QualityService
        entry, missing = QualityService().create_entry({
            "被检咨询": "INQU-0002", "质检标准": "处理准确性", "抽检评分": "30",
        })
        assert entry["abnormal"] is True

    def test_get_quality_stats(self, isolated_store):
        from app.services.quality import QualityService
        _seed_row("quality", 被检咨询="IQ1", 质检标准="话术规范", 抽检评分="90", 整改意见="",
                  status="已确认", 登记编号="Q01", 负责人="t", 生效版本="v1", 备注说明="")
        stats = QualityService().get_quality_stats()
        assert "average" in stats


class TestKnowledgeService:

    def test_search_by_category(self, isolated_store):
        from app.services.knowledge import KnowledgeService
        _seed_row("knowledge", 条目标题="视频FAQ", 所属分类="播放体验", 内容摘要="常见播放问题",
                  更新日期="2026-11-29", status="已确认", 登记编号="K01",
                  负责人="t", 生效版本="v1", 备注说明="")
        results = KnowledgeService().search_by_category("播放体验")
        assert len(results) > 0

    def test_fulltext_search(self, isolated_store):
        from app.services.knowledge import KnowledgeService
        _seed_row("knowledge", 条目标题="退款流程", 所属分类="支付退款", 内容摘要="退款方法",
                  更新日期="2026-11-29", status="已确认", 登记编号="K02",
                  负责人="t", 生效版本="v1", 备注说明="")
        svc = KnowledgeService()
        assert len(svc.fulltext_search("退款")) > 0
        assert len(svc.fulltext_search("不存在xyz")) == 0


class TestLabelToolService:

    def test_submit_label_syncs_keywords(self, isolated_store):
        from app.services.label_tool import LabelToolService
        from app.store import store
        svc = LabelToolService()
        entry, missing = svc.create_entry({
            "原始文本": "怎么退款", "标注类别": "支付退款", "标注人员": "标注员A",
        })
        assert not missing
        updated, msg = svc.run_action(entry["id"], "提交标注")
        assert updated["status"] == "已确认"
        kws = [r for r in store.rows("keyword_lib") if "LABE" in str(r.get("备注说明", ""))]
        assert len(kws) > 0

    def test_get_training_dataset(self, isolated_store):
        from app.services.label_tool import LabelToolService
        _seed_row("label_tool", 原始文本="登录无验证码", 标注类别="账户登录", 标注人员="tester",
                  标注日期="2026-11-29", status="已确认", 登记编号="L01",
                  负责人="t", 生效版本="v1", 备注说明="")
        dataset = LabelToolService().get_training_dataset()
        assert len(dataset) > 0


class TestThresholdService:

    def test_update_threshold_revokes_old(self, isolated_store):
        from app.services.threshold import ThresholdService
        from app.store import store
        svc = ThresholdService()
        e1, m1 = svc.create_entry({
            "参数名称": "min_confidence", "当前阈值": "0.15", "生效时间": "2026-11-29",
        })
        e1, msg = svc.run_action(e1["id"], "更新阈值")
        e2, m2 = svc.create_entry({
            "参数名称": "min_confidence", "当前阈值": "0.25", "生效时间": "2026-11-30",
        })
        e2, msg = svc.run_action(e2["id"], "更新阈值")
        assert store.find("threshold", e1["id"])["status"] == "已撤回"
        assert store.find("threshold", e2["id"])["status"] == "已确认"

    def test_get_effective_threshold(self, isolated_store):
        from app.services.threshold import ThresholdService
        assert ThresholdService().get_effective_threshold("min_confidence") is None


class TestSeedData:

    def test_seed_data_has_all_modules(self, isolated_store):
        from app.store import store
        names = store.module_names()
        assert len(names) == 18
        assert "inquiry" in names

    def test_seed_data_has_content(self, isolated_store):
        from app.store import store
        for module in store.module_names():
            assert len(store.rows(module)) > 0, f"Module {module} empty"

class TestConfidenceGate:
    """门槛发布回执：两项成组发布、重复幂等、快照不回改、复核单固定门槛。"""

    def _publish(self, **values):
        from app.services.threshold import ThresholdService
        values.setdefault("调整原因", "test")
        return ThresholdService().publish_gate(values)

    def test_publish_returns_single_receipt_with_both_values(self, isolated_store):
        from app.services.threshold import ThresholdService
        receipt, errors = self._publish(最低置信度=0.65, 前两名分差=0.09)
        assert not errors
        assert receipt["回执编号"] == "GATE-0001"
        assert receipt["最低置信度"] == 0.65
        assert receipt["前两名分差"] == 0.09
        assert receipt["status"] == "已确认"
        gate = ThresholdService().get_effective_gate()
        assert gate["来源"] == "门槛发布回执"
        assert gate["完整一组"] == {"最低置信度": 0.65, "前两名分差": 0.09}
        assert gate["回执编号"] == "GATE-0001"

    def test_republish_identical_pair_returns_same_receipt(self, isolated_store):
        from app.services.threshold import ThresholdService
        service = ThresholdService()
        first, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        duplicate, errors = service.publish_gate({"最低置信度": "0.650", "前两名分差": "0.09"})
        assert not errors
        assert duplicate["id"] == first["id"]
        assert duplicate["回执编号"] == first["回执编号"]
        assert len(service.list_gate_receipts()) == 1

    def test_publishing_new_pair_keeps_old_receipt_immutable(self, isolated_store):
        from app.services.threshold import ThresholdService
        service = ThresholdService()
        strict, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        loose, _ = self._publish(最低置信度=0.55, 前两名分差=0.05)
        rows = service.list_gate_receipts()
        assert [row["回执编号"] for row in rows] == ["GATE-0001", "GATE-0002"]
        old = service.get_gate_snapshot(strict["回执编号"])
        assert old["完整一组"] == {"最低置信度": 0.65, "前两名分差": 0.09}
        active = service.get_effective_gate()
        assert active["回执编号"] == loose["回执编号"]
        assert active["完整一组"] == {"最低置信度": 0.55, "前两名分差": 0.05}

    def test_invalid_member_blocks_whole_group(self, isolated_store):
        from app.services.threshold import ThresholdService
        from app.store import store
        service = ThresholdService()
        good, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        receipts_before = len(service.list_gate_receipts())
        rows_before = len(store.rows("threshold"))
        entry, errors = service.create_entry({
            "参数名称": "confidence_gate", "最低置信度": "1.20", "前两名分差": "0.09",
        })
        assert entry is None
        assert errors
        assert len(service.list_gate_receipts()) == receipts_before
        assert len(store.rows("threshold")) == rows_before
        assert service.get_effective_gate()["回执编号"] == good["回执编号"]
        assert service.get_effective_gate()["完整一组"] == {
            "最低置信度": 0.65, "前两名分差": 0.09}

    def test_partial_config_uses_existing_default_for_missing_side(self, isolated_store):
        from app.services.threshold import ThresholdService
        from app.store import store
        with store.edit("threshold"):
            rows = store.rows("threshold")
            rows.append({
                "id": 90, "参数名称": "min_confidence", "当前阈值": "0.70",
                "生效时间": "2026-12-01", "调整原因": "单项配置", "登记编号": "THRE-0090",
                "负责人": "t", "生效版本": "v1", "备注说明": "", "status": "已确认",
                "pending": False, "abnormal": False,
            })
        gate = ThresholdService().get_effective_gate()
        assert gate["来源"] == "既有配置"
        assert gate["最低置信度"] == 0.70
        assert gate["前两名分差"] == 0.05  # 未配置的一项沿用既有默认值
        assert gate["回执编号"] is None

    def test_no_config_uses_legacy_defaults(self, isolated_store):
        from app.services.threshold import ThresholdService
        gate = ThresholdService().get_effective_gate()
        assert gate["最低置信度"] == 0.55
        assert gate["前两名分差"] == 0.05

    def test_sla_update_does_not_change_published_gate(self, isolated_store):
        from app.services.threshold import ThresholdService
        service = ThresholdService()
        receipt, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        sla, _ = service.create_entry({
            "参数名称": "sla_first_response", "当前阈值": "30", "生效时间": "2026-12-03"})
        service.run_action(sla["id"], "更新阈值")
        gate = service.get_effective_gate()
        assert gate["回执编号"] == receipt["回执编号"]
        assert gate["完整一组"] == {"最低置信度": 0.65, "前两名分差": 0.09}

    def test_judging_never_mixes_two_receipt_versions(self, isolated_store):
        from app.services.threshold import ThresholdService
        service = ThresholdService()
        strict, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        decision_strict = service.judge_scores(0.60, 0.53, service.get_gate_snapshot(
            strict["回执编号"]))
        assert decision_strict["需人工复核"] is True
        assert decision_strict["门槛回执"] == "GATE-0001"
        assert decision_strict["完整一组"] == {"最低置信度": 0.65, "前两名分差": 0.09}
        # 混读（0.65 + 0.05）会把 0.60/0.53 误判为自动分流；成组读取不会出现。
        assert decision_strict["分差"] == 0.07

        loose, _ = self._publish(最低置信度=0.55, 前两名分差=0.05)
        decision_loose = service.judge_scores(0.60, 0.53)
        assert decision_loose["自动分流"] is True
        assert decision_loose["门槛回执"] == loose["回执编号"]
        assert decision_loose["完整一组"] == {"最低置信度": 0.55, "前两名分差": 0.05}

    def test_review_ticket_freezes_gate_and_takeover_uses_receipt(self, isolated_store):
        from app.services.human_review import HumanReviewService
        from app.services.threshold import ThresholdService
        from app.store import store
        service = ThresholdService()
        strict, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        with store.edit("human_review"):
            rows = store.rows("human_review")
            rows.append({
                "id": 800, "原预测分类": "播放体验(低置信度)", "人工判定": "",
                "修正原因": "低置信度自动转复核", "复核人": "", "登记编号": "HUMA-0800",
                "负责人": "t", "生效版本": "gate-v1", "备注说明": "", "status": "草稿",
                "pending": True, "abnormal": False, "关联咨询": "INQU-0800",
                "关联预测": "INTE-0800", "门槛回执编号": strict["回执编号"],
                "门槛回执": strict["回执编号"], "最低置信度": 0.65, "前两名分差": 0.09,
                "判停分数": "0.60", "备选分数": "0.53", "分流结果": "转人工复核",
                "人工复核状态": "待接手",
            })
        review_service = HumanReviewService()
        detail = review_service.get_ticket_detail(800)
        assert detail["复核单记录的门槛"]["门槛回执编号"] == "GATE-0001"
        assert detail["复核单记录的门槛"]["最低置信度"] == 0.65
        assert detail["复核单记录的门槛"]["前两名分差"] == 0.09
        assert detail["重新判停"]["需人工复核"] is True

        # 运营重新发布一组更宽的门槛，不能改写这张复核单，也不能重新派单。
        loose, _ = self._publish(最低置信度=0.55, 前两名分差=0.05)
        count_before = sum(1 for row in store.rows("human_review")
                           if str(row.get("关联咨询")) == "INQU-0800")
        detail = review_service.get_ticket_detail(800)
        assert detail["复核单记录的门槛"]["最低置信度"] == 0.65
        assert detail["复核单记录的门槛"]["前两名分差"] == 0.09
        assert detail["原门槛回执"]["完整一组"] == {"最低置信度": 0.65, "前两名分差": 0.09}
        assert detail["当前生效门槛"]["回执编号"] == loose["回执编号"]
        assert detail["重新判停"]["分流结果"] == "自动分流"
        assert detail["人工复核状态"] == "待接手"

        entry, message = review_service.run_action(800, "接手复核")
        assert entry is not None
        assert entry["人工复核状态"] == "已接手"
        assert entry["门槛回执编号"] == "GATE-0001"
        assert entry["最低置信度"] == 0.65
        assert sum(1 for row in store.rows("human_review")
                   if str(row.get("关联咨询")) == "INQU-0800") == count_before
        assert "GATE-0001" in message

    def test_takeover_rejects_unknown_receipt(self, isolated_store):
        from app.services.human_review import HumanReviewService
        from app.store import store
        with store.edit("human_review"):
            rows = store.rows("human_review")
            rows.append({
                "id": 801, "原预测分类": "播放体验", "人工判定": "", "修正原因": "转复核",
                "复核人": "", "登记编号": "HUMA-0801", "负责人": "t", "生效版本": "v1",
                "备注说明": "", "status": "草稿", "pending": True, "abnormal": False,
                "门槛回执编号": "GATE-9999", "分流结果": "转人工复核", "人工复核状态": "待接手",
            })
        entry, message = HumanReviewService().run_action(801, "接手复核")
        assert entry is None
        assert "GATE-9999" in message

    def test_inquiry_prediction_records_full_gate_pair(self, isolated_store):
        from app.services.inquiry import InquiryService
        from app.services.threshold import ThresholdService
        from app.store import store
        _seed_row("category", 类别名称="播放体验", 关键词集="播放,视频,卡顿", 启用状态="已启用",
                  status="已确认", 优先级="1", 登记编号="C03", 负责人="t",
                  生效版本="v1", 备注说明="")
        _seed_row("keyword_lib", 关键词="视频播放", 所属类别="播放体验", status="已确认",
                  匹配权重="2.0", 登记编号="K06", 添加日期="2026-11-29",
                  负责人="t", 生效版本="v1", 备注说明="")
        receipt, _ = self._publish(最低置信度=0.65, 前两名分差=0.09)
        InquiryService().create_entry({
            "用户编号": "USR-002", "咨询内容": "视频播放一直卡顿怎么办",
            "咨询渠道": "在线客服", "负责人": "测试员",
        })
        predictions = [row for row in store.rows("intent_predict")
                       if row.get("原始咨询") == "视频播放一直卡顿怎么办"]
        assert predictions
        pred = predictions[-1]
        assert pred["门槛回执"] == receipt["回执编号"]
        assert pred["最低置信度"] == 0.65
        assert pred["前两名分差"] == 0.09
        assert ThresholdService().get_effective_gate()["完整一组"] == {
            "最低置信度": 0.65, "前两名分差": 0.09}
        reviews = [row for row in store.rows("human_review")
                   if row.get("关联预测") == pred["登记编号"]]
        if pred.get("abnormal"):
            assert reviews
            assert reviews[-1]["门槛回执编号"] == receipt["回执编号"]
