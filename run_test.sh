#!/bin/bash
# 生成访客消息的辅助函数
export ANTHROPIC_API_KEY="${ANTHROPIC_API_KEY:?please set ANTHROPIC_API_KEY in your env or .env before running}"
cd "/Users/zhujiahao/Claude code/ttm-tester"
python3 visitor.py "$1"
