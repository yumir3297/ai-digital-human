"""重建 RAG 向量索引（ChromaDB），基于最新数据库内容"""
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services.rag.index_publication import rebuild_managed_index


async def rebuild() -> None:
    print(">>> 开始构建向量索引（可能需要几分钟）...")
    async with AsyncSessionLocal() as session:
        report = await rebuild_managed_index(session, get_settings())
    print(f">>> 向量索引发布完成：{report.collection_name}，已索引 {report.indexed_chunks}/{report.total_chunks} 个分块")
    print(f"    构建耗时: {report.duration_ms}ms")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    try:
        asyncio.run(rebuild())
    except Exception:
        logging.exception("无法确认向量索引发布成功。请检查错误后重试，或使用管理端 POST /api/admin/build-rag-index。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
