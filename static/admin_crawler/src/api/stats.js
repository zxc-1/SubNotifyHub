import { get } from './client.js';

// source: 'sht' | 't66y' | 'x1080x' | 'all'
export const getSectionStock = (source = 'sht') => get('/stats/section-stock', { source });
