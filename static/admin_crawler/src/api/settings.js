import { get, post } from './client.js';

export const load = () => get('/settings');
export const save = (payload) => post('/settings', {}, payload);
export const test115 = (cookie = '') => post('/settings/test-115', {}, { cookie });
export const testCd2 = (payload = {}) => post('/settings/test-cd2', {}, payload);
