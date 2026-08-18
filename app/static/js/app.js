/* Safe Tunnel Optimizer 前端脚本 */

document.addEventListener('DOMContentLoaded', function () {
  // 初始化 lucide 图标
  if (window.lucide) {
    lucide.createIcons();
  }
});

// HTMX 内容替换后重新初始化图标
document.body.addEventListener('htmx:afterSwap', function () {
  if (window.lucide) {
    lucide.createIcons();
  }
});

// HTMX 请求错误提示
document.body.addEventListener('htmx:responseError', function (evt) {
  console.error('HTMX 请求失败', evt.detail);
  alert('推理请求失败，请查看后端日志');
});
