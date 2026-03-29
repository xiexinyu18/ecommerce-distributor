"""
AI内容改写模块
支持多种文案风格：抖音口播、小红书种草、快手老铁风
"""
import os
import json
import re
import yaml
from typing import List, Dict, Optional
from pathlib import Path
from openai import OpenAI
from dataclasses import dataclass


@dataclass
class RewriteResult:
    """改写结果"""
    original_title: str
    rewritten_title: str
    original_desc: str
    rewritten_desc: str
    style: str
    hashtags: List[str]
    word_count: int
    check_words: List[str]  # 违禁词列表


class AITextRewriter:
    """AI文案改写器"""
    
    SUPPORTED_STYLES = ['xiaohongshu', 'douyin', 'kuaishou']
    
    def __init__(self, config_path: str = None):
        # 加载配置
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"
        
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)
        
        self.ai_config = self.config.get('ai_config', {})
        self.banned_words = self.config.get('banned_words', {})
        
        # 初始化OpenAI客户端
        api_key = self.ai_config.get('api_key', '')
        base_url = self.ai_config.get('base_url', 'https://api.openai.com/v1')
        
        if api_key:
            self.client = OpenAI(api_key=api_key, base_url=base_url)
            self.available = True
        else:
            self.client = None
            self.available = False
            print("⚠️ 未配置AI API Key，文案改写功能不可用")
    
    def rewrite(self, title: str, description: str, style: str, 
                custom_prompt: str = None) -> RewriteResult:
        """
        改写文案
        
        Args:
            title: 原标题
            description: 原描述
            style: 风格 (xiaohongshu/douyin/kuaishou)
            custom_prompt: 自定义Prompt
            
        Returns:
            RewriteResult: 改写结果
        """
        if not self.available:
            raise RuntimeError("AI服务未配置或不可用")
        
        if style not in self.SUPPORTED_STYLES:
            raise ValueError(f"不支持的风格: {style}，支持的风格: {self.SUPPORTED_STYLES}")
        
        # 获取风格Prompt
        if custom_prompt:
            prompt_template = custom_prompt
        else:
            prompt_template = self.ai_config.get('styles', {}).get(style, '')
        
        # 构建Prompt
        prompt = self._build_prompt(prompt_template, title, description)
        
        # 调用AI
        response = self.client.chat.completions.create(
            model=self.ai_config.get('model', 'gpt-4o-mini'),
            messages=[
                {"role": "system", "content": "你是一位专业的内容创作者，擅长根据产品信息创作吸引人的营销文案。"},
                {"role": "user", "content": prompt}
            ],
            temperature=0.8,
            max_tokens=1500
        )
        
        result_text = response.choices[0].message.content
        
        # 解析结果
        return self._parse_result(result_text, title, description, style)
    
    def _build_prompt(self, template: str, title: str, description: str) -> str:
        """构建Prompt"""
        product_info = f"""
## 产品信息

**商品标题**: {title}

**商品描述**: 
{description}

---
"""
        return template + "\n\n" + product_info + "\n请直接输出改写后的文案，不需要解释。"
    
    def _parse_result(self, result_text: str, original_title: str, 
                      original_desc: str, style: str) -> RewriteResult:
        """解析AI返回结果"""
        # 提取标题（假设第一行或以"标题:"开头）
        title_patterns = [
            r'标题[：:]\s*(.+?)(?:\n|$)',
            r'^(.+?)(?:\n|$)',  # 第一行
        ]
        
        rewritten_title = original_title
        for pattern in title_patterns:
            match = re.search(pattern, result_text, re.MULTILINE)
            if match:
                potential_title = match.group(1).strip()
                if len(potential_title) > 5 and len(potential_title) < 100:
                    rewritten_title = potential_title
                    break
        
        # 提取正文内容
        content = result_text
        
        # 移除标题部分得到正文
        for pattern in title_patterns:
            content = re.sub(pattern, '', content, count=1, flags=re.MULTILINE)
        
        # 提取话题标签
        hashtags = re.findall(r'#[\w\u4e00-\u9fa5]+', content)
        hashtags = list(set(hashtags))[:10]  # 去重，最多10个
        
        # 清理内容
        rewritten_desc = content.strip()
        
        # 违禁词检测
        check_words = self._check_banned_words(rewritten_desc + ' ' + rewritten_title, style)
        
        return RewriteResult(
            original_title=original_title,
            rewritten_title=rewritten_title,
            original_desc=original_desc,
            rewritten_desc=rewritten_desc,
            style=style,
            hashtags=hashtags,
            word_count=len(rewritten_desc),
            check_words=check_words
        )
    
    def _check_banned_words(self, text: str, platform: str) -> List[str]:
        """检测违禁词"""
        found_words = []
        platform_banned = self.banned_words.get(platform, [])
        
        for word in platform_banned:
            if word in text:
                found_words.append(word)
        
        return found_words
    
    def batch_rewrite(self, products: List[Dict], style: str) -> List[RewriteResult]:
        """批量改写"""
        results = []
        for product in products:
            try:
                result = self.rewrite(
                    title=product.get('title', ''),
                    description=product.get('description', ''),
                    style=style
                )
                results.append(result)
            except Exception as e:
                print(f"改写失败: {e}")
                results.append(None)
        
        return [r for r in results if r]
    
    def get_style_options(self) -> Dict[str, str]:
        """获取可选的风格列表"""
        return {
            'xiaohongshu': '小红书种草风',
            'douyin': '抖音口播风',
            'kuaishou': '快手老铁风'
        }
