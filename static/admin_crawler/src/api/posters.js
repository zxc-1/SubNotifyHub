import { get, post } from './client.js';

export const list    = ()        => get('/posters');
export const refresh = ()        => post('/posters/refresh');
export const deliver = (id)      => post('/posters/deliver', { id });
export const detail  = (id)      => get(`/posters/${id}`);
