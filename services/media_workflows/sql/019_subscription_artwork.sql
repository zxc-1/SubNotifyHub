-- 订阅的海报、背景图（TMDB 相对路径）和年份：每轮运行取到 TMDB 详情时写入，旧订阅用回填命令补
ALTER TABLE mw_subscriptions ADD COLUMN poster_path TEXT CHECK (poster_path IS NULL OR (substr(poster_path,1,1)='/' AND length(poster_path) BETWEEN 2 AND 200));
ALTER TABLE mw_subscriptions ADD COLUMN backdrop_path TEXT CHECK (backdrop_path IS NULL OR (substr(backdrop_path,1,1)='/' AND length(backdrop_path) BETWEEN 2 AND 200));
ALTER TABLE mw_subscriptions ADD COLUMN year INTEGER CHECK (year IS NULL OR year BETWEEN 1800 AND 9999);
