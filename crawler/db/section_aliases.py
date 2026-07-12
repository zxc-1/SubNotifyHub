from __future__ import annotations

# 抓取侧板块名 → 库内规范板块名 的种子映射。
#
# 背景：三个源（sehuatang / t66y / x1080x）论坛上的真实版块名带有
# “原创 / 高清 / 系列 / HD” 等后缀，而库内历史数据（public.article.section）
# 存的是简化的规范名。抓取管线 crawler/pipeline/item_upsert.py 的
# _resolve_section_alias 会在写入时查 public.crawler_section_alias 表，
# 命中则把 section 改写成 canonical_name，从而让新抓取数据与历史数据统一到同一套名字。
#
# 每条 (source, alias_name, canonical_name)：
#   source         —— 源 id；空串 '' 表示对所有源生效（此表暂不使用全局别名）
#   alias_name     —— 抓取侧真实版块名（section_map 的键，见各插件 + source_metadata）
#   canonical_name —— 库内规范名（public.article.section 现有 DISTINCT 值）
#
# 恒等映射（抓取侧名 == 库内名，如 4K原版 / VR视频区 / 欧美无码 / 三级写真 /
# 韩国主播 / 动漫原创 / 主播精选 / 探花精选 / FC2 等）无需登记，原样落库即可。
SECTION_ALIAS_SEED: tuple[tuple[str, str, str], ...] = (
    # sehuatang（fid 见 crawler/plugins/sehuatang.py）
    ("sehuatang", "国产原创", "国内成人"),
    ("sehuatang", "亚洲无码原创", "亚洲无码"),
    ("sehuatang", "亚洲有码原创", "亚洲有码"),
    ("sehuatang", "高清中文字幕", "中文字幕"),
    ("sehuatang", "素人有码系列", "素人有码"),
    # x1080x（BT综合区 fid=244 内 typeid，见 crawler/plugins/x1080x.py）
    ("x1080x", "有码HD", "亚洲有码"),
    ("x1080x", "无码HD", "亚洲无码"),
    ("x1080x", "FC2HD", "FC2"),
    ("x1080x", "MGSHD", "MGS"),
    ("x1080x", "国产品牌", "国内成人"),
    # t66y（fid 见 crawler/plugins/t66y.py；库内暂无 t66y 历史数据，按同一规范集归一）
    ("t66y", "亚洲无码原创", "亚洲无码"),
    ("t66y", "亚洲有码原创", "亚洲有码"),
    ("t66y", "欧美原创", "欧美无码"),
    ("t66y", "国产原创", "国内成人"),
    ("t66y", "中字原创", "中文字幕"),
)
