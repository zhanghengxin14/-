## 便利贴（Qt / PySide6 版）

### 功能
- 多行便签（富文本）
- 选中一段文字后：**底色高亮**、**清除底色**、**下划线**
- **始终置顶**（可切换）
- **背景图**：铺满窗口并居中裁剪
  - **`assets/` 文件夹自动**：把图片放进程序目录下的 `assets`（见下方路径），勾选「文件夹自动」后会自动选一个当背景（文件夹变动会自动刷新）
  - **手动选择**：点「背景图…」任选路径（会自动关闭文件夹自动）
- **自动保存**：内容（HTML）、窗口位置大小、置顶、背景图路径、主题
- **一键打开图片文件夹**：按钮「打开图片文件夹」会直接打开下方的 `assets` 目录（方便拖拽放图）

### assets 文件夹（自动背景）
请将图片放到：

**`C:\Users\25167\bianlitie_qt\assets`**

多张图片时的选择规则：
- 若有以下文件名（任意扩展名：png/jpg/jpeg/webp/bmp/gif）会优先：**`cover` → `wallpaper` → `bg` → `background`**
- 否则按**文件名排序**（不区分大小写）取第一张

程序里勾选 **「文件夹自动」** 才会启用该机制。

### 安装依赖
```powershell
pip install pyside6
```
<img width="662" height="543" alt="image" src="https://github.com/user-attachments/assets/6ced008b-28f4-4c91-9b09-7b490c9af5d0" />

### 运行
```powershell
cd C:\Users\25167\bianlitie_qt
python .\便利贴_qt.py
```

### 数据保存位置
`%LOCALAPPDATA%\BianLiTieQt\state.json`

