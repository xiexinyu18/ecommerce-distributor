"""
图片处理模块
功能：智能裁剪、去水印、滤镜处理、镜像翻转
"""
import os
import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageEnhance
from typing import List, Tuple, Optional, Dict
from pathlib import Path
from dataclasses import dataclass
import yaml


@dataclass
class CropConfig:
    """裁剪配置"""
    target_ratio: Tuple[int, int]  # 如 (9, 16)
    min_crop_ratio: float = 0.8   # 最小裁剪比例
    padding_ratio: float = 0.1    # 留白比例


class ImageProcessor:
    """图片处理器"""
    
    # 各平台推荐尺寸
    PLATFORM_SIZES = {
        'douyin': {'ratio': (9, 16), 'name': '抖音竖屏'},
        'xiaohongshu_3_4': {'ratio': (3, 4), 'name': '小红书3:4'},
        'xiaohongshu_1_1': {'ratio': (1, 1), 'name': '小红书1:1'},
        'kuaishou': {'ratio': (9, 16), 'name': '快手竖屏'},
        'weishi': {'ratio': (16, 9), 'name': '视频号横屏'}
    }
    
    def __init__(self, config_path: str = None):
        # 加载配置
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"
        
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)
        
        self.image_config = self.config.get('image_processing', {})
        self.quality = self.image_config.get('quality', 95)
        self.max_width = self.image_config.get('max_width', 1920)
    
    def process_image(self, image_path: str, operations: List[str], 
                     save_path: str = None) -> str:
        """
        处理单张图片
        
        Args:
            image_path: 图片路径
            operations: 操作列表，如 ['resize', 'blur', 'flip', 'watermark_remove']
            save_path: 保存路径
            
        Returns:
            处理后的图片路径
        """
        img = Image.open(image_path)
        
        for op in operations:
            if op == 'resize':
                img = self._resize(img)
            elif op == 'flip':
                img = self._flip(img)
            elif op == 'blur':
                img = self._add_blur(img)
            elif op == 'sharpen':
                img = self._sharpen(img)
            elif op == 'enhance':
                img = self._enhance(img)
            elif op == 'filter_warm':
                img = self._apply_filter(img, 'warm')
            elif op == 'filter_cool':
                img = self._apply_filter(img, 'cool')
            elif op == 'filter_bw':
                img = img.convert('L')
        
        if save_path is None:
            save_path = self._generate_output_path(image_path, 'processed')
        
        img.save(save_path, quality=self.quality, optimize=True)
        return save_path
    
    def crop_for_platform(self, image_path: str, platform: str, 
                          save_path: str = None) -> str:
        """
        按平台要求裁剪图片
        
        Args:
            image_path: 原图路径
            platform: 平台标识
            save_path: 保存路径
            
        Returns:
            裁剪后的图片路径
        """
        if platform not in self.PLATFORM_SIZES:
            raise ValueError(f"不支持的平台: {platform}")
        
        ratio = self.PLATFORM_SIZES[platform]['ratio']
        img = Image.open(image_path)
        
        cropped = self._smart_crop(img, ratio)
        
        if save_path is None:
            save_path = self._generate_output_path(image_path, platform)
        
        cropped.save(save_path, quality=self.quality, optimize=True)
        return save_path
    
    def batch_crop(self, image_paths: List[str], platform: str) -> List[str]:
        """批量裁剪"""
        results = []
        for path in image_paths:
            try:
                result = self.crop_for_platform(path, platform)
                results.append(result)
            except Exception as e:
                print(f"裁剪失败 {path}: {e}")
                results.append(None)
        
        return results
    
    def _smart_crop(self, img: Image.Image, target_ratio: Tuple[int, int]) -> Image.Image:
        """
        智能裁剪，保持主体在中心
        使用OpenCV进行主体检测
        """
        target_w, target_h = target_ratio
        target_ratio_float = target_w / target_h
        
        img_w, img_h = img.size
        current_ratio = img_w / img_h
        
        # 计算裁剪区域
        if current_ratio > target_ratio_float:
            # 图片太宽，需要裁剪宽度
            new_w = int(img_h * target_ratio_float)
            offset = (img_w - new_w) // 2
            left = offset
            upper = 0
            right = offset + new_w
            lower = img_h
        else:
            # 图片太高，需要裁剪高度
            new_h = int(img_w / target_ratio_float)
            offset = (img_h - new_h) // 2
            left = 0
            upper = offset
            right = img_w
            lower = offset + new_h
        
        # 使用OpenCV检测主体位置（如果可用）
        try:
            img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
            
            # 使用阈值分割找主体
            _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            
            # 找轮廓
            contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            if contours:
                # 获取最大轮廓的中心点
                largest = max(contours, key=cv2.contourArea)
                x, y, w, h = cv2.boundingRect(largest)
                center_y = y + h // 2
                
                # 调整裁剪区域，使主体更居中
                img_h = img.size[1]
                half_crop_h = (lower - upper) // 2
                new_upper = max(0, center_y - half_crop_h)
                new_lower = min(img_h, new_upper + (lower - upper))
                
                # 确保不越界
                if new_lower - new_upper < (lower - upper):
                    upper = new_upper
                    lower = new_lower
                    
        except Exception as e:
            print(f"主体检测失败，使用中心裁剪: {e}")
        
        return img.crop((left, upper, right, lower))
    
    def _resize(self, img: Image.Image) -> Image.Image:
        """调整图片大小"""
        if img.width > self.max_width:
            ratio = self.max_width / img.width
            new_height = int(img.height * ratio)
            return img.resize((self.max_width, new_height), Image.Resampling.LANCZOS)
        return img
    
    def _flip(self, img: Image.Image) -> Image.Image:
        """镜像翻转"""
        return img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    
    def _add_blur(self, img: Image.Image) -> Image.Image:
        """添加高斯模糊"""
        radius = self.image_config.get('watermark_removal', {}).get('blur_radius', 15)
        return img.filter(ImageFilter.GaussianBlur(radius=radius))
    
    def _sharpen(self, img: Image.Image) -> Image.Image:
        """锐化"""
        return img.filter(ImageFilter.SHARPEN)
    
    def _enhance(self, img: Image.Image) -> Image.Image:
        """增强对比度和饱和度"""
        # 增强对比度
        enhancer = ImageEnhance.Contrast(img)
        img = enhancer.enhance(1.2)
        
        # 增强饱和度
        enhancer = ImageEnhance.Color(img)
        img = enhancer.enhance(1.15)
        
        return img
    
    def _apply_filter(self, img: Image.Image, filter_type: str) -> Image.Image:
        """应用滤镜"""
        if filter_type == 'warm':
            # 暖色调
            r, g, b = img.split()
            r = r.point(lambda x: min(255, int(x * 1.1)))
            b = b.point(lambda x: int(x * 0.9))
            return Image.merge('RGB', (r, g, b))
        elif filter_type == 'cool':
            # 冷色调
            r, g, b = img.split()
            r = r.point(lambda x: int(x * 0.9))
            b = b.point(lambda x: min(255, int(x * 1.1)))
            return Image.merge('RGB', (r, g, b))
        return img
    
    def remove_watermark(self, image_path: str, save_path: str = None,
                        watermark_positions: List[Tuple[int, int, int, int]] = None) -> str:
        """
        去除水印（基础版）
        
        Args:
            image_path: 图片路径
            save_path: 保存路径
            watermark_positions: 水印区域 [(x1, y1, x2, y2), ...]
            
        Returns:
            处理后的图片路径
        """
        img = cv2.imread(image_path)
        
        if img is None:
            raise ValueError(f"无法读取图片: {image_path}")
        
        if watermark_positions:
            for x1, y1, x2, y2 in watermark_positions:
                # 使用周围像素填充
                roi = img[y1:y2, x1:x2]
                if roi.size > 0:
                    # 计算周围像素的平均值
                    top = img[max(0, y1-10):y1, x1:x2]
                    bottom = img[y2:min(img.shape[0], y2+10), x1:x2]
                    avg_color = np.mean([top.mean(axis=(0,1)), bottom.mean(axis=(0,1))], axis=0)
                    
                    # 填充
                    img[y1:y2, x1:x2] = avg_color
        
        if save_path is None:
            save_path = self._generate_output_path(image_path, 'nowatermark')
        
        cv2.imwrite(save_path, img, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        return save_path
    
    def smart_watermark_removal(self, image_path: str, save_path: str = None) -> str:
        """
        智能去水印（使用AI模型辅助）
        这里使用基础图像处理方法，更高级的可以用Django等深度学习模型
        """
        img = Image.open(image_path)
        img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        
        # 转灰度
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        
        # 检测边缘（可能包含水印边缘）
        edges = cv2.Canny(gray, 50, 150)
        
        # 形态学操作
        kernel = np.ones((3, 3), np.uint8)
        dilated = cv2.dilate(edges, kernel, iterations=2)
        
        # 找可能的文字区域
        contours, _ = cv2.findContours(dilated, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        
        # 筛选可能是水印的区域（图片底部或角落的小区域）
        h, w = img_cv.shape[:2]
        watermark_regions = []
        
        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            area = cw * ch
            
            # 过滤太小或太大的区域
            if area < 100 or area > (w * h * 0.1):
                continue
            
            # 检测是否在常见水印位置
            is_corner = (x < w * 0.2 or x > w * 0.8) or (y < h * 0.2 or y > h * 0.8)
            
            if is_corner:
                watermark_regions.append((x, y, x + cw, y + ch))
        
        # 去除检测到的区域
        for x1, y1, x2, y2 in watermark_regions:
            # 使用周围像素均值填充
            mask = np.zeros(img_cv.shape[:2], np.uint8)
            mask[y1:y2, x1:x2] = 1
            
            # 修复
            img_cv = cv2.inpaint(img_cv, mask, 3, cv2.INPAINT_TELEA)
        
        if save_path is None:
            save_path = self._generate_output_path(image_path, 'nowatermark')
        
        result = cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB)
        Image.fromarray(result).save(save_path, quality=self.quality, optimize=True)
        
        return save_path
    
    def create_cover(self, main_images: List[str], text: str,
                    platform: str = 'xiaohongshu') -> str:
        """
        创建封面图
        
        Args:
            main_images: 主图路径列表
            text: 封面文字
            platform: 平台
            
        Returns:
            封面图路径
        """
        if not main_images:
            raise ValueError("没有提供主图")
        
        # 使用第一张图
        img = Image.open(main_images[0])
        
        # 裁剪为平台比例
        img = self._smart_crop(img, self.PLATFORM_SIZES[platform]['ratio'])
        
        # 添加文字
        from PIL import ImageDraw, ImageFont
        
        draw = ImageDraw.Draw(img)
        
        # 尝试加载字体
        try:
            font_size = min(img.width, img.height) // 10
            font = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", font_size)
        except:
            font = ImageFont.load_default()
        
        # 绘制阴影
        shadow_color = (0, 0, 0)
        text_color = (255, 255, 255)
        
        # 计算文字位置（底部居中）
        bbox = draw.textbbox((0, 0), text, font=font)
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        x = (img.width - text_w) // 2
        y = img.height - text_h - 50
        
        # 画阴影
        draw.text((x + 2, y + 2), text, fill=shadow_color, font=font)
        # 画文字
        draw.text((x, y), text, fill=text_color, font=font)
        
        save_path = self._generate_output_path(main_images[0], 'cover')
        img.save(save_path, quality=self.quality, optimize=True)
        
        return save_path
    
    def _generate_output_path(self, original_path: str, suffix: str) -> str:
        """生成输出文件路径"""
        path = Path(original_path)
        stem = path.stem
        ext = path.suffix
        output_dir = path.parent / 'processed'
        output_dir.mkdir(exist_ok=True)
        return str(output_dir / f"{stem}_{suffix}{ext}")
