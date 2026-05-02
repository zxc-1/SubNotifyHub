import { get, post } from './client.js';

export const list   = ()                  => get('/tasks');
export const upsert = (payload)           => post('/tasks/upsert', {}, payload);
export const remove = (id)                => post('/tasks/remove', { id });
export const toggle = (id, enabled)       => post('/tasks/toggle', { id, enabled });
export const run    = (id)                => post('/tasks/run', { id });
