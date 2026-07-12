from __future__ import annotations

# ruff: noqa: E501

PREPARE_IMPORT_WORK_TABLES_SQL = """
        DROP TABLE IF EXISTS temp.import_source_rows;
        DROP TABLE IF EXISTS temp.import_matches;
        DROP TABLE IF EXISTS temp.import_work;
        DROP TABLE IF EXISTS temp.import_stats;
        DROP TABLE IF EXISTS temp.import_inserted_map;
        DROP TABLE IF EXISTS temp.import_targets;

        CREATE TEMP TABLE import_source_rows AS
        SELECT
          r.row_number,
          r.source,
          r.identity_key,
          r.identity_canonical_detail_url,
          r.stored_detail_url,
          json_extract(r.payload_json, '$.tid') AS tid,
          json_extract(r.payload_json, '$.number') AS number,
          json_extract(r.payload_json, '$.title') AS title,
          json_extract(r.payload_json, '$.publish_date') AS publish_date,
          json_extract(r.payload_json, '$.magnet') AS magnet,
          json_extract(r.payload_json, '$.magnet_hash') AS magnet_hash,
          json_extract(r.payload_json, '$.preview_images') AS preview_images,
          json_extract(r.payload_json, '$.size') AS size,
          json_extract(r.payload_json, '$.section') AS section,
          json_extract(r.payload_json, '$.category') AS category,
          json_extract(r.payload_json, '$.sub_type') AS sub_type,
          json_extract(r.payload_json, '$.create_time') AS create_time,
          json_extract(r.payload_json, '$.update_time') AS update_time,
          json_extract(r.payload_json, '$.emby') AS emby,
          COALESCE(json_extract(r.payload_json, '$.extra_raw'), '{}') AS extra_raw_json,
          COALESCE(json_extract(r.payload_json, '$.insert_raw'), '{}') AS insert_raw_json
        FROM import_stage.rows r
        WHERE r.row_number IN (
          SELECT MIN(row_number)
          FROM import_stage.rows
          GROUP BY identity_key
        );

        CREATE TEMP TABLE import_matches (
          row_number INTEGER NOT NULL,
          article_id INTEGER NOT NULL,
          PRIMARY KEY (row_number, article_id)
        );

        INSERT OR IGNORE INTO import_matches(row_number, article_id)
        SELECT s.row_number, a.id
        FROM import_source_rows s
        JOIN public.article a
          ON a.detail_url IS NOT NULL
         AND a.detail_url <> ''
         AND s.identity_canonical_detail_url IS NOT NULL
         AND s.identity_canonical_detail_url <> ''
         AND a.detail_url = s.identity_canonical_detail_url;

        INSERT OR IGNORE INTO import_matches(row_number, article_id)
        SELECT s.row_number, a.id
        FROM import_source_rows s
        JOIN public.article a
          ON a.detail_url IS NOT NULL
         AND a.detail_url <> ''
         AND s.stored_detail_url IS NOT NULL
         AND s.stored_detail_url <> ''
         AND a.detail_url = s.stored_detail_url;

        INSERT OR IGNORE INTO import_matches(row_number, article_id)
        SELECT s.row_number, a.id
        FROM import_source_rows s
        JOIN import_stage.row_tid_candidates tc
          ON tc.row_number = s.row_number
        JOIN public.article a
          ON tc.source = s.source
         AND a.source = tc.source
         AND a.tid = tc.tid_candidate;

        CREATE TEMP TABLE import_work AS
        WITH match_summary AS (
          SELECT row_number, COUNT(*) AS match_count, MIN(article_id) AS target_article_id
          FROM import_matches
          GROUP BY row_number
        )
        SELECT
          s.*,
          COALESCE(s.stored_detail_url, s.identity_canonical_detail_url) AS incoming_detail_url,
          COALESCE(ms.match_count, 0) AS match_count,
          ms.target_article_id,
          a.title AS existing_title,
          a.magnet AS existing_magnet,
          a.publish_date AS existing_publish_date,
          a.magnet_hash AS existing_magnet_hash,
          a.preview_images AS existing_preview_images,
          a.size AS existing_size,
          a.section AS existing_section,
          a.category AS existing_category,
          a.sub_type AS existing_sub_type,
          a.number AS existing_number,
          a.detail_url AS existing_detail_url,
          a.updated_at AS existing_updated_at,
          (
            COALESCE(s.update_time, s.create_time) IS NOT NULL
            AND a.updated_at IS NOT NULL
            AND COALESCE(s.update_time, s.create_time) < a.updated_at
          ) AS is_older,
          COALESCE(am.raw, '{}') AS existing_raw,
              (
                    (_empty(a.detail_url) = 1 AND _empty(COALESCE(s.stored_detail_url, s.identity_canonical_detail_url)) = 0)
                    OR (_empty(a.publish_date) = 1 AND _empty(s.publish_date) = 0)
                OR (_empty(a.magnet_hash) = 1 AND _empty(s.magnet_hash) = 0)
                OR (_empty(a.preview_images) = 1 AND _empty(s.preview_images) = 0)
            OR (_empty(a.size) = 1 AND _empty(s.size) = 0)
            OR (_empty(a.section) = 1 AND _empty(s.section) = 0)
                OR (_empty(a.category) = 1 AND _empty(s.category) = 0)
                OR (_empty(a.sub_type) = 1 AND _empty(s.sub_type) = 0)
                OR (_empty(a.number) = 1 AND _empty(s.number) = 0)
                OR (
                  NOT (
                    COALESCE(s.update_time, s.create_time) IS NOT NULL
                    AND a.updated_at IS NOT NULL
                    AND COALESCE(s.update_time, s.create_time) < a.updated_at
                  )
                  AND (
                    (_empty(a.title) = 0 AND _empty(s.title) = 0 AND CAST(a.title AS TEXT) <> CAST(s.title AS TEXT))
                    OR (_empty(a.magnet) = 0 AND _empty(s.magnet) = 0 AND CAST(a.magnet AS TEXT) <> CAST(s.magnet AS TEXT))
                    OR (_empty(a.publish_date) = 0 AND _empty(s.publish_date) = 0 AND CAST(a.publish_date AS TEXT) <> CAST(s.publish_date AS TEXT))
                    OR (_empty(a.magnet_hash) = 0 AND _empty(s.magnet_hash) = 0 AND CAST(a.magnet_hash AS TEXT) <> CAST(s.magnet_hash AS TEXT))
                    OR (_empty(a.preview_images) = 0 AND _empty(s.preview_images) = 0 AND CAST(a.preview_images AS TEXT) <> CAST(s.preview_images AS TEXT))
                    OR (_empty(a.size) = 0 AND _empty(s.size) = 0 AND CAST(a.size AS TEXT) <> CAST(s.size AS TEXT))
                    OR (_empty(a.section) = 0 AND _empty(s.section) = 0 AND CAST(a.section AS TEXT) <> CAST(s.section AS TEXT))
                    OR (_empty(a.category) = 0 AND _empty(s.category) = 0 AND CAST(a.category AS TEXT) <> CAST(s.category AS TEXT))
                    OR (_empty(a.sub_type) = 0 AND _empty(s.sub_type) = 0 AND CAST(a.sub_type AS TEXT) <> CAST(s.sub_type AS TEXT))
                    OR (_empty(a.number) = 0 AND _empty(s.number) = 0 AND CAST(a.number AS TEXT) <> CAST(s.number AS TEXT))
                  )
                )
              ) AS article_changed,
              (
                _json_patch_changes(COALESCE(am.raw, '{}'), s.extra_raw_json) = 1
              ) AS raw_changed,
          (
            COALESCE(s.update_time, s.create_time) IS NOT NULL
            AND a.updated_at IS NOT NULL
            AND COALESCE(s.update_time, s.create_time) < a.updated_at
            AND (
              (_empty(a.title) = 0 AND _empty(s.title) = 0 AND CAST(a.title AS TEXT) <> CAST(s.title AS TEXT))
              OR (_empty(a.magnet) = 0 AND _empty(s.magnet) = 0 AND CAST(a.magnet AS TEXT) <> CAST(s.magnet AS TEXT))
              OR (_empty(a.publish_date) = 0 AND _empty(s.publish_date) = 0 AND CAST(a.publish_date AS TEXT) <> CAST(s.publish_date AS TEXT))
              OR (_empty(a.size) = 0 AND _empty(s.size) = 0 AND CAST(a.size AS TEXT) <> CAST(s.size AS TEXT))
              OR (_empty(a.section) = 0 AND _empty(s.section) = 0 AND CAST(a.section AS TEXT) <> CAST(s.section AS TEXT))
              OR (_empty(a.category) = 0 AND _empty(s.category) = 0 AND CAST(a.category AS TEXT) <> CAST(s.category AS TEXT))
              OR (_empty(a.sub_type) = 0 AND _empty(s.sub_type) = 0 AND CAST(a.sub_type AS TEXT) <> CAST(s.sub_type AS TEXT))
              OR (_empty(a.number) = 0 AND _empty(s.number) = 0 AND CAST(a.number AS TEXT) <> CAST(s.number AS TEXT))
            )
          ) AS stale_changed
        FROM import_source_rows s
        LEFT JOIN match_summary ms ON ms.row_number = s.row_number
        LEFT JOIN public.article a ON a.id = ms.target_article_id
        LEFT JOIN public.article_meta am ON am.article_id = ms.target_article_id;

        CREATE TEMP TABLE import_stats AS
        SELECT
          SUM(CASE WHEN match_count = 0 THEN 1 ELSE 0 END) AS insert_rows,
          SUM(CASE WHEN match_count = 1 AND (article_changed OR raw_changed) THEN 1 ELSE 0 END) AS update_rows,
          SUM(CASE WHEN match_count = 1 AND NOT article_changed AND NOT raw_changed AND NOT stale_changed THEN 1 ELSE 0 END) AS skip_rows,
          SUM(CASE WHEN match_count = 1 AND NOT article_changed AND NOT raw_changed AND stale_changed THEN 1 ELSE 0 END) AS stale_rows
        FROM import_work;
"""

APPLY_IMPORT_INSERT_SQL = """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, first_seen_at,
          last_seen_at, created_at, updated_at
        )
        SELECT
          tid,
          source,
          COALESCE(title, ''),
          publish_date,
          COALESCE(magnet, ''),
          magnet_hash,
          COALESCE(preview_images, '[]'),
          COALESCE(stored_detail_url, identity_canonical_detail_url),
          size,
          section,
          category,
          sub_type,
          number,
          COALESCE(create_time, CURRENT_TIMESTAMP),
          COALESCE(update_time, create_time, CURRENT_TIMESTAMP),
          COALESCE(create_time, CURRENT_TIMESTAMP),
          COALESCE(update_time, create_time, CURRENT_TIMESTAMP)
        FROM import_work
        WHERE match_count = 0;
"""

# committing 关键写入前，先给 import_work 建临时索引：让下面的 inserted_map 双通道 JOIN 与
# REST 里 UPDATE 的 target_article_id 相关子查询都能走索引，把 O(N²) 降到 O(N·logN)。
# incoming_detail_url / (source,tid) 对应 article 的两条唯一 identity；target_article_id 供
# UPDATE 的相关子查询按命中文章反查 import_work 一行。
CREATE_IMPORT_WORK_INDEXES_SQL = """
        CREATE INDEX IF NOT EXISTS temp.idx_import_work_incoming_detail_url
          ON import_work(incoming_detail_url);
        CREATE INDEX IF NOT EXISTS temp.idx_import_work_source_tid
          ON import_work(source, tid);
        CREATE INDEX IF NOT EXISTS temp.idx_import_work_target
          ON import_work(target_article_id);
"""

# 把新插入行映射回 article.id。旧实现把 detail_url 与 (source,tid) 两条通道用 OR 写进单条
# JOIN 的 ON 里，SQLite 无法跨 OR 用索引，退化成 article×import_work 的嵌套全表扫描
# （41万×41万，实测 >90s 卡死，是 committing 4-5 分钟的唯一病根）。拆成两条 UNION ALL 分支后，
# 每条都是等值 JOIN，分别走 article 的 uq_article_detail_url 与 uq_article_source_tid 唯一索引。
# 语义等价：match_count=0 表示导入前无任何 identity 命中，插入后仅新行匹配，两通道结果一致；
# 因此按 incoming_detail_url 是否为空分流（有 URL 走 URL 通道，无 URL 走 source+tid 通道），
# 不会漏映射，也不会把一行映射到两篇不同文章。
APPLY_IMPORT_INSERTED_MAP_SQL = """
        CREATE TEMP TABLE import_inserted_map AS
        SELECT row_number, MIN(article_id) AS article_id
        FROM (
          SELECT w.row_number AS row_number, a.id AS article_id
          FROM import_work w
          JOIN public.article a
            ON a.detail_url = w.incoming_detail_url
          WHERE w.match_count = 0
            AND w.incoming_detail_url IS NOT NULL
            AND w.incoming_detail_url <> ''
          UNION ALL
          SELECT w.row_number AS row_number, a.id AS article_id
          FROM import_work w
          JOIN public.article a
            ON a.source = w.source AND a.tid = w.tid
          WHERE w.match_count = 0
            AND (w.incoming_detail_url IS NULL OR w.incoming_detail_url = '')
        )
        GROUP BY row_number;
"""

APPLY_IMPORT_REST_SQL = """

        CREATE TEMP TABLE import_targets AS
        SELECT row_number, target_article_id AS article_id
        FROM import_work
        WHERE match_count = 1
        UNION ALL
        SELECT row_number, article_id
        FROM import_inserted_map;

        INSERT INTO public.article_meta (article_id, raw, updated_at)
        SELECT t.article_id, w.insert_raw_json, CURRENT_TIMESTAMP
        FROM import_targets t
        JOIN import_work w ON w.row_number = t.row_number
        WHERE w.match_count = 0;

        INSERT INTO public.article_flags (article_id, emby, created_at, updated_at)
        SELECT t.article_id, CASE WHEN COALESCE(w.emby, 0) = 0 THEN 0 ELSE 1 END, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM import_targets t
        JOIN import_work w ON w.row_number = t.row_number
        WHERE w.match_count = 0;

        INSERT OR IGNORE INTO public.article_flags (article_id, emby, created_at, updated_at)
        SELECT t.article_id, CASE WHEN COALESCE(w.emby, 0) = 0 THEN 0 ELSE 1 END, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM import_targets t
        JOIN import_work w ON w.row_number = t.row_number
        WHERE w.match_count = 1;

            UPDATE public.article
            SET
              title = CASE WHEN _empty((SELECT title FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                             AND (
                               _empty(title) = 1
                               OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                             )
                           THEN (SELECT title FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE title END,
              magnet = CASE WHEN _empty((SELECT magnet FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                              AND (
                                _empty(magnet) = 1
                                OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                              )
                            THEN (SELECT magnet FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE magnet END,
              detail_url = CASE WHEN _empty(detail_url) = 1
                                  AND _empty((SELECT incoming_detail_url FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                THEN (SELECT incoming_detail_url FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                ELSE detail_url END,
              publish_date = CASE WHEN _empty((SELECT publish_date FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                    AND (
                                      _empty(publish_date) = 1
                                      OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                    )
                                  THEN (SELECT publish_date FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE publish_date END,
              magnet_hash = CASE WHEN _empty((SELECT magnet_hash FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                   AND (
                                     _empty(magnet_hash) = 1
                                     OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                   )
                                 THEN (SELECT magnet_hash FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE magnet_hash END,
              preview_images = CASE WHEN _empty((SELECT preview_images FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                      AND (
                                        _empty(preview_images) = 1
                                        OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                      )
                                    THEN (SELECT preview_images FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE preview_images END,
              size = CASE WHEN _empty((SELECT size FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                            AND (
                              _empty(size) = 1
                              OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                            )
                          THEN (SELECT size FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE size END,
              section = CASE WHEN _empty((SELECT section FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                               AND (
                                 _empty(section) = 1
                                 OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                               )
                             THEN (SELECT section FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE section END,
              category = CASE WHEN _empty((SELECT category FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                AND (
                                  _empty(category) = 1
                                  OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                )
                              THEN (SELECT category FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE category END,
              sub_type = CASE WHEN _empty((SELECT sub_type FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                                AND (
                                  _empty(sub_type) = 1
                                  OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                                )
                              THEN (SELECT sub_type FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE sub_type END,
              number = CASE WHEN _empty((SELECT number FROM import_work WHERE target_article_id = article.id LIMIT 1)) = 0
                              AND (
                                _empty(number) = 1
                                OR (SELECT is_older = 0 FROM import_work WHERE target_article_id = article.id LIMIT 1)
                              )
                            THEN (SELECT number FROM import_work WHERE target_article_id = article.id LIMIT 1) ELSE number END,
              updated_at = CURRENT_TIMESTAMP
        WHERE id IN (
          SELECT target_article_id
          FROM import_work
          WHERE match_count = 1 AND article_changed
        );

        INSERT INTO public.article_meta (article_id, raw, updated_at)
        SELECT target_article_id, extra_raw_json, CURRENT_TIMESTAMP
        FROM import_work
        WHERE match_count = 1 AND raw_changed
        ON CONFLICT(article_id) DO UPDATE SET
          raw = json_patch(public.article_meta.raw, excluded.raw),
          updated_at = CURRENT_TIMESTAMP;
"""
