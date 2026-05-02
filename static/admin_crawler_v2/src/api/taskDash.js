import { get } from './client.js';

// range: 'day' | 'week' | 'month'
export const getDash = (range = 'day') => get('/task-dash', { range });
