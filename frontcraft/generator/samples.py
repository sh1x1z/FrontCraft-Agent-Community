"""Shared synthetic documents for the workbench and standalone exports."""

from datetime import datetime, timedelta, timezone


def sample_documents() -> list[dict[str, object]]:
    start = datetime(2026, 12, 16, 10, 20, tzinfo=timezone.utc)
    names = [
        "设备接入规范.pdf", "产品路线图.pdf", "客服流程说明.docx", "数据字典.xlsx",
        "权限设计说明.md", "部署手册.pdf", "告警响应流程.md", "服务目录.csv",
        "知识库使用指南.docx", "接口变更记录.md", "数据保留策略.pdf", "客服升级流程.docx",
        "云资源目录.xlsx", "团队入职手册.pdf", "审计字段说明.md", "周会纪要.docx",
        "接入规范.pdf", "故障复盘报告.md", "搜索索引说明.pdf", "内容审核办法.docx",
        "产品发布清单.xlsx", "用户反馈汇总.csv", "安全响应手册.pdf",
    ]
    failed_ids = {1, 5, 7, 10, 12, 14, 16, 17, 18, 20, 22, 23}
    records = []
    for index, name in enumerate(names, 1):
        status = "FAILED" if index in failed_ids else ("READY", "PROCESSING", "PENDING")[(index - 1) % 3]
        records.append({
            "id": f"doc-{index:03d}", "name": name, "status": status,
            "updatedAt": (start - timedelta(hours=abs(index - 17))).isoformat().replace("+00:00", "Z"),
            "errorMessage": None if status != "FAILED" else (
                None if index == 22 else "格式无法识别" if index == 17 else f"第 {index} 项存在待处理问题"
            ),
        })
    return sorted(records, key=lambda record: record["updatedAt"], reverse=True)
