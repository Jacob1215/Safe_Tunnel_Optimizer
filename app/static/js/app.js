/* Safe Tunnel Optimizer 前端脚本 */

document.addEventListener('DOMContentLoaded', function () {
  // 初始化 lucide 图标
  if (window.lucide) {
    lucide.createIcons();
  }
  bindImageUploaders(document.body);
  bindGradeJudge(document.body);
  bindFaceSelector(document.body);
});

// HTMX 内容替换后重新初始化图标与上传卡片交互
document.body.addEventListener('htmx:afterSwap', function (evt) {
  if (window.lucide) {
    lucide.createIcons();
  }
  var elt = evt.detail && evt.detail.elt ? evt.detail.elt : document.body;
  bindImageUploaders(elt);
  bindGradeJudge(elt);
  bindFaceSelector(elt);
});

// HTMX 请求错误提示
document.body.addEventListener('htmx:responseError', function (evt) {
  console.error('HTMX 请求失败', evt.detail);
  alert('请求失败：' + (evt.detail && evt.detail.xhr
    ? (evt.detail.xhr.status + ' ' + (evt.detail.xhr.statusText || ''))
    : '请查看后端日志'));
});

/**
 * V0.0.2：给所有 .upload-input（隐藏文件输入）绑定：
 *  - 选择文件后本地预览（不等到服务器回显即可看到新图）
 *  - 拖拽上传（整个 label 容器为 drop 区）
 *  - 大于 5MB 时本地拦截并提示，避免等到服务端 HTTP 413 才报错
 */
function bindImageUploaders(root) {
  var inputs = root.querySelectorAll('input.upload-input');
  for (var i = 0; i < inputs.length; i++) {
    var input = inputs[i];
    if (input.dataset.stoBound === '1') continue;
    input.dataset.stoBound = '1';

    var previewId = input.getAttribute('data-preview');
    var emptyId = input.getAttribute('data-empty-label');
    var preview = previewId ? document.getElementById(previewId) : null;
    var emptyEl = emptyId ? document.getElementById(emptyId) : null;
    var label = input.closest('label');

    input.addEventListener('change', function (e) {
      var file = e.target.files && e.target.files[0];
      if (file) applyFile(file, preview, emptyEl, label);
    });

    if (label) {
      // 拖拽进入：高亮 dashed 边框（用 outline 防布局抖动）
      label.addEventListener('dragenter', function (ev) {
        ev.preventDefault();
        label.classList.add('border-primary', 'bg-[var(--sto-surface-blue-light)]/50');
      });
      label.addEventListener('dragover', function (ev) {
        ev.preventDefault();
      });
      label.addEventListener('dragleave', function (ev) {
        ev.preventDefault();
        label.classList.remove('border-primary', 'bg-[var(--sto-surface-blue-light)]/50');
      });
      label.addEventListener('drop', function (ev) {
        ev.preventDefault();
        label.classList.remove('border-primary', 'bg-[var(--sto-surface-blue-light)]/50');
        var files = ev.dataTransfer && ev.dataTransfer.files;
        if (!files || !files.length) return;
        var f = files[0];
        if (!/^image\/(jpeg|png|webp)$/i.test(f.type || '')) {
          alert('仅支持 JPG / PNG / WEBP 图片');
          return;
        }
        // 把拖入的文件注入隐藏 input，表单提交时会带上
        var dt = new DataTransfer();
        dt.items.add(f);
        input.files = dt.files;
        applyFile(f, preview, emptyEl, label);
      });
    }
  }
}

/**
 * V0.0.3：围岩级别「判断」按钮 —— 读取下拉选择并输出（仅手动选择，不参与推理）。
 */
function bindGradeJudge(root) {
  var btn = root.querySelector('#grade-judge-btn');
  if (!btn || btn.dataset.stoBound === '1') return;
  btn.dataset.stoBound = '1';

  btn.addEventListener('click', function () {
    var sel = document.getElementById('rock_grade');
    var out = document.getElementById('grade-output');
    if (!sel || !out) return;
    var val = sel.value;
    out.textContent = val ? '当前围岩级别：' + val : '未选择围岩级别';
  });
}

function applyFile(file, preview, emptyEl, label) {
  // 1) 本地先挡一下 5MB 上限
  if (file.size > 5 * 1024 * 1024) {
    alert('图片过大：单张上限 5MB，当前 ' + (file.size / 1024 / 1024).toFixed(1) + 'MB');
    return;
  }

  // 2) 文件名显示
  var fnLine = label && label.querySelector('[class*="-filename"]');
  if (fnLine) {
    fnLine.textContent = file.name + ' (' + (file.size / 1024).toFixed(0) + ' KB)';
  }

  // 3) 本地预览
  if (preview) {
    var reader = new FileReader();
    reader.onload = function (e) {
      preview.src = e.target.result;
      preview.classList.remove('hidden');
    };
    reader.readAsDataURL(file);
  }
  if (emptyEl) emptyEl.classList.add('hidden');
  if (label) label.classList.add('has-file');
}

/**
 * V0.0.5 形象面貌页：工作面列表单选（L24：纵向表格）。
 *  - 点击行任意位置即选中该行
 *  - 选中的行加 .is-selected（蓝色背景 + 左侧 3px 描边）
 *  - 底部"围岩支护智能推荐"按钮在选中前 disabled，选中后解除
 *  - 底部提示文字同步显示"已选工作面：<名称>"
 *  - 兼容 V0.0.4 .face-card 旧元素（如果残留）—— 双选择器都处理
 */
function bindFaceSelector(root) {
  var form = root.querySelector ? root.querySelector('#face-selector') : null;
  if (!form) return;
  if (form.dataset.stoBound === '1') return;
  form.dataset.stoBound = '1';

  // V0.0.5：列表行（.face-row）优先；保留 .face-card 兜底以防旧模板缓存
  var rows = form.querySelectorAll('.face-row, .face-card');
  var btn = form.querySelector('#recommend-btn');
  var hint = form.querySelector('#selected-hint');

  function setSelected(row) {
    for (var i = 0; i < rows.length; i++) rows[i].classList.remove('is-selected');
    row.classList.add('is-selected');
    var input = row.querySelector('input[type=radio]');
    if (input) input.checked = true;
    if (btn) {
      btn.disabled = false;
      btn.classList.remove('btn-recommend');
    }
    if (hint) {
      var name = row.getAttribute('data-face-name') || '已选';
      hint.innerHTML = '<i data-lucide="check-circle" class="w-3.5 h-3.5 inline align-[-2px] text-primary"></i> 已选工作面：<strong>' + name + '</strong>';
      if (window.lucide) lucide.createIcons();
    }
  }

  for (var i = 0; i < rows.length; i++) {
    (function (row) {
      // V0.0.8 BUG FIX：之前 e.target.closest('a, button, input') 命中 row 内的 <input type=radio>
      // → 直接 return，导致点击 td 里的 span / 文字 无法选中行、recommend-btn 永远 disabled。
      // 修复：只对真正的"按钮 / 链接"提前 return；radio 由 change 事件单独处理；
      // 其他点击（span、td 文字、空白处）都视为选中行。
      row.addEventListener('click', function (e) {
        if (e.target.closest('a, button')) return;
        if (e.target.tagName === 'INPUT') return;
        setSelected(row);
      });
      var input = row.querySelector('input[type=radio]');
      if (input) {
        input.addEventListener('change', function () {
          if (this.checked) setSelected(row);
        });
      }
    })(rows[i]);
  }
}
