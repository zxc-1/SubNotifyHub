from __future__ import annotations


class CrawlerDeliverSettings:
    """NSFW 爬虫 CloudDrive2（cd2）投递配置。

    这些 env key 历史上只由 crawler/config.py 通过 os.getenv 读取；
    迁移到统一配置中心后改由 pydantic Settings（读 .env 文件）提供，
    使其能在管理后台配置页统一管理（field_registry 的 crawler_cd2 section）。

    保留废弃别名 CD2_URL / CD2_API_KEY 仅用于读取回退（build_config 里
    base_url→url、token→api_key），不在配置页暴露。
    """

    CRAWLER_DELIVER_CD2_ENABLED: bool = False
    CRAWLER_SAVE_PATH_CD2: str = ""
    CRAWLER_DELIVER_CD2_MODE: str = "cloudapi"
    CRAWLER_DELIVER_CD2_BASE_URL: str = ""
    CRAWLER_DELIVER_CD2_USERNAME: str = ""
    CRAWLER_DELIVER_CD2_PASSWORD: str = ""
    CRAWLER_DELIVER_CD2_GRPC_ADDR: str = ""
    CRAWLER_DELIVER_CD2_TOKEN: str = ""
    CRAWLER_DELIVER_CD2_CLOUD_NAME: str = ""
    CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID: str = ""
    CRAWLER_DELIVER_CD2_AUTO_MKDIR: bool = True
    CRAWLER_DELIVER_CD2_WEBHOOK_SECRET: str = ""

    # 废弃别名，仅用于读取回退（不在配置页暴露）。
    CD2_URL: str = ""
    CD2_API_KEY: str = ""


__all__ = ["CrawlerDeliverSettings"]
