#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""检查 Emby 配置"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.dedup.factory import get_emby_ops, _get_emby_config

# 检查配置
base_url, api_key = _get_emby_config()
print(f"EMBY_BASE_URL: {base_url or '未设置'}")
print(f"EMBY_API_KEY: {api_key[:8] + '...' if api_key else '未设置'}")

# 检查 EmbySpaceOps
emby_ops = get_emby_ops()
print(f"EmbySpaceOps: {'已创建' if emby_ops else '创建失败'}")
