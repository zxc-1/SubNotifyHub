// api/sources.js —— 数据源选择 (115 目录树 + Emby 媒体库)
import { get } from './client.js';

/** 获取 115 离线下载路径 (TG 同款下拉, 作为目录树根入口) */
export function list115DownPaths() {
    return get('/sources/115/downpaths');
}

/**
 * 列出 115 目录下的子文件夹 (仅文件夹, 用于目录树浏览)
 * @param {Object} opts { cid=0, offset=0, limit=200 }
 */
export function list115Folders(opts = {}) {
    return get('/sources/115/folders', {
        cid: opts.cid != null ? opts.cid : 0,
        offset: opts.offset || 0,
        limit: opts.limit || 200,
    });
}

/** 列出 Emby 媒体库 */
export function listEmbyLibraries() {
    return get('/sources/emby/libraries');
}
