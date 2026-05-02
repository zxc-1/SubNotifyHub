// Mock 路由：把 (method, path, params) 分发到对应 mock 模块
// 上线后整个 mock/ 目录可删除，client.js 直接走 fetch
import * as Posters  from './posters.js';
import * as Tasks    from './tasks.js';
import * as TaskDash from './taskDash.js';
import * as Stats    from './stats.js';

// 模拟网络延迟
function delay(data, ms = 80) {
    return new Promise(resolve => setTimeout(() => resolve(data), ms));
}

export function mockResolve(method, path, params = {}, body = null) {
    const key = `${method.toUpperCase()} ${path}`;
    switch (key) {
        // ---- Posters ----
        case 'GET /posters':       return delay(Posters.listAll());
        case 'POST /posters/refresh': return delay(Posters.refresh());
        case 'POST /posters/deliver': {
            const id = Number(params.id);
            const ok = Math.random() > 0.18;
            Posters.setStatus(id, ok ? 'delivered' : 'failed');
            return delay({ ok, id }, 800);
        }

        // ---- Tasks ----
        case 'GET /tasks':         return delay(Tasks.listAll());
        case 'POST /tasks/upsert': return delay(Tasks.upsert(body));
        case 'POST /tasks/remove': { Tasks.remove(params.id); return delay({ ok: true }); }
        case 'POST /tasks/toggle': return delay(Tasks.toggle(params.id, params.enabled));
        case 'POST /tasks/run':    return delay(Tasks.runOnce(params.id), 1200);

        // ---- Task dashboard ----
        case 'GET /task-dash':     return delay(TaskDash.getDashData(params.range));

        // ---- DB Stats ----
        case 'GET /stats/section-stock': return delay(Stats.getSectionStock(params.source));
    }
    return Promise.reject(new Error(`mock: no route ${key}`));
}
