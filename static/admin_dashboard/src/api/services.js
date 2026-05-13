import { get, getWithCache } from './client.js';

export function fetchServices(opts = {}) {
    return getWithCache('/services', 'services', opts);
}

export function refreshServices() {
    return get('/services', { refresh: 1 });
}
