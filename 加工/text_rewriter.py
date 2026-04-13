"""
AI内容改写模块
支持多种文案风格：抖音口播、小红书种草、快手老铁风
支持图片识别生成文案（GPT-4o视觉能力）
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
class ImageGenResult:
    """图片生成结果"""
    title: str
    content: str
    hashtags: List[str]
    product_info: str
    platform: str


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
    
    # 平台风格提示词
    STYLE_PROMPTS = {
        'xiaohongshu': """你是一位小红书种草达人，擅长写让人忍不住下单的种草文案。

请根据图片中的商品信息，写一篇小红书种草文案：
- 开头要有代入感，emoji活泼（如"姐妹们！""真的绝！"）
- 语气亲切自然，像朋友推荐
- 描述商品的外观、质感、使用感
- 适当制造"买了不亏"的感觉
- 结尾引导互动（问大家有没有同款）
- 适量使用话题标签 #xxx
- 300-500字
- 输出格式：
  标题：（严格20字以内，含汉字与emoji表情，超出会导致无法发布）
  正文：（种草文案）
  话题：（#标签1 #标签2 #标签3，3-5个相关话题）""",

        'douyin': """你是一位抖音带货主播，擅长写有感染力的口播脚本。

请根据图片中的商品信息，写一个抖音口播脚本：
- 开头用"家人们！""宝宝们！"点燃气氛
- 语气热情有感染力，像直播带货
- 突出商品卖点、性价比、限时优惠感
- 结尾有促单话术（抢完就没了）
- 适合短视频口播，150-300字
- 输出格式：
  标题：（严格20字以内，含汉字与emoji，与抖音信息流/流媒体标题展示一致，超出会导致无法发布）
  正文：（口播脚本）
  话题：（#标签1 #标签2）""",

        'kuaishou': """你是一位快手老铁风格主播，擅长写接地气的带货文案。

请根据图片中的商品信息，写快手老铁风格文案：
- 语气豪爽亲切，像跟老朋友聊天
- 使用"老铁们！"等元素
- 真实感强，像真实使用体验
- 接地气，不浮夸
- 300字左右
- 输出格式：
  标题：（快手风格标题）
  正文：（老铁风格文案）
  话题：（#标签1 #标签2）"""
    }
    
    def __init__(self, config_path: str = None):
        # 加载配置
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"
        
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)
        
        self.ai_config = self.config.get('ai_config', {})
        self.banned_words = self.config.get('banned_words', {})
        
        # 初始化客户端
        api_key = self.ai_config.get('api_key', '')
        base_url = self.ai_config.get('base_url', 'https://api.openai.com/v1')
        self.provider = self.ai_config.get('provider', 'openai')
        
        if api_key:
            self.client = OpenAI(api_key=api_key, base_url=base_url)
            self.available = True
        else:
            self.client = None
            self.available = False
            print("⚠️ 未配置AI API Key，文案改写功能不可用")

    @staticmethod
    def clamp_xiaohongshu_title(title: str, max_chars: int = 20) -> str:
        """
        短标题平台（小红书笔记、抖音图文/短视频标题等）常见约 20 字上限（含 emoji）；
        按 Unicode 码位截断，避免发布失败。
        """
        if not title:
            return title
        t = title.strip()
        if len(t) <= max_chars:
            return t
        return t[:max_chars].rstrip()
    
    def generate_from_image(self, image_data_url: str, platform: str = 'xiaohongshu') -> ImageGenResult:
        """
        输入图片，生成平台文案
        
        Args:
            image_data_url: 图片的 data URL (data:image/jpeg;base64,...)
            platform: 目标平台 (xiaohongshu / douyin / kuaishou)
        
        Returns:
            ImageGenResult: 生成结果
        """
        if not self.available:
            raise RuntimeError("AI服务未配置")
        
        if platform not in self.STYLE_PROMPTS:
            platform = 'xiaohongshu'
        
        prompt = self.STYLE_PROMPTS[platform]
        model = self.ai_config.get('model', 'Qwen/Qwen3-VL-8B-Instruct')
        
        if self.provider == 'doubao':
            # 豆包视觉 API（火山引擎）
            # endpoint: /api/v3/chat/completions
            response = self.client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": image_data_url
                                }
                            },
                            {
                                "type": "text",
                                "text": prompt
                            }
                        ]
                    }
                ],
                max_tokens=1500,
                temperature=0.85
            )
        else:
            # OpenAI 兼容格式
            response = self.client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": prompt
                            },
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": image_data_url,
                                    "detail": "high"
                                }
                            }
                        ]
                    }
                ],
                max_tokens=1500,
                temperature=0.85
            )
        
        result_text = response.choices[0].message.content
        return self._parse_image_gen_result(result_text, platform)
    
    def _parse_image_gen_result(self, text: str, platform: str) -> ImageGenResult:
        """解析图片生成结果"""
        title = ''
        content = ''
        hashtags = []
        product_info = ''
        
        # 提取标题
        title_match = re.search(r'标题[：:]\s*(.+?)(?:\n|$)', text, re.MULTILINE)
        if title_match:
            title = title_match.group(1).strip()
        
        # 提取正文（标题之后到话题之前的内容）
        content_section = text
        if title_match:
            content_section = text[title_match.end():]
        
        # 移除话题标签行得到正文
        hashtag_line_match = re.search(r'话题[：:]\s*(.+?)(?:\n|$)', content_section, re.MULTILINE)
        if hashtag_line_match:
            content = content_section[:hashtag_line_match.start()].strip()
        else:
            content = content_section.strip()
        
        # 移除正文中的话题标签
        content_lines = []
        for line in content.split('\n'):
            if not re.match(r'^#[\S]', line.strip()):
                content_lines.append(line)
        content = '\n'.join(content_lines).strip()
        
        # 提取话题标签
        if hashtag_line_match:
            tag_line = hashtag_line_match.group(1)
            hashtags = re.findall(r'#[\w\u4e00-\u9fa5]+', tag_line)
            hashtags = list(dict.fromkeys(hashtags))[:8]  # 去重，最多8个
        else:
            hashtags = re.findall(r'#[\w\u4e00-\u9fa5]+', text)
            hashtags = list(dict.fromkeys(hashtags))[:8]
        
        # 从原文中提取商品关键词作为 product_info
        info_lines = re.findall(r'[商产名品]名[称品][：:]\s*(.+?)(?:\n|$)', text)
        product_info = ' '.join(info_lines).strip() if info_lines else ''

        raw_title = title or ('好物推荐' if platform == 'douyin' else '种草推荐')
        if platform in ('xiaohongshu', 'douyin'):
            raw_title = self.clamp_xiaohongshu_title(raw_title)

        return ImageGenResult(
            title=raw_title,
            content=content,
            hashtags=hashtags,
            product_info=product_info,
            platform=platform
        )

    def rewrite(
        self,
        title: str,
        description: str,
        style: str,
        custom_prompt: Optional[str] = None,
    ) -> RewriteResult:
        """改写文案"""
        if not self.available:
            raise RuntimeError("AI服务未配置或不可用")

        if style not in self.SUPPORTED_STYLES:
            raise ValueError(f"不支持的风格: {style}，支持的风格: {self.SUPPORTED_STYLES}")

        if custom_prompt:
            prompt_template = custom_prompt
        else:
            prompt_template = self.ai_config.get('styles', {}).get(style, '')

        prompt = self._build_prompt(prompt_template, title, description)

        response = self.client.chat.completions.create(
            model=self.ai_config.get('model', 'gpt-4o-mini'),
            messages=[
                {
                    "role": "system",
                    "content": "你是一位专业的内容创作者，擅长根据产品信息创作吸引人的营销文案。",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.8,
            max_tokens=1500,
        )

        result_text = response.choices[0].message.content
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

        if style in ('xiaohongshu', 'douyin'):
            rewritten_title = self.clamp_xiaohongshu_title(rewritten_title)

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
