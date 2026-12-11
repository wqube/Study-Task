function installDemoCursor() {
  const overlay = document.createElement('div');
  overlay.id = 'demo-cursor';
  overlay.setAttribute('popover', 'manual');
  overlay.setAttribute('aria-hidden', 'true');
  Object.assign(overlay.style, {
    position: 'fixed', inset: '0', width: '100%', height: '100%', margin: '0',
    border: '0', padding: '0', background: 'transparent', pointerEvents: 'none', overflow: 'hidden',
  });

  const arrow = document.createElement('span');
  Object.assign(arrow.style, {
    position: 'absolute', top: '0', left: '0',
    filter: 'drop-shadow(1px 1px 1px #182637) drop-shadow(-1px -1px 1px #182637)',
  });
  arrow.innerHTML = '<span style="display:block;width:22px;height:28px;background:white;' +
    'clip-path:polygon(0 0, 0 83%, 27% 65%, 48% 100%, 64% 91%, 43% 57%, 86% 57%)"></span>';

  const ring = document.createElement('span');
  Object.assign(ring.style, {
    position: 'absolute', top: '-13px', left: '-13px', width: '26px', height: '26px',
    border: '3px solid #c14d08', borderRadius: '50%', boxShadow: '0 0 0 1px #fff', opacity: '0',
  });
  overlay.append(ring, arrow);

  function move(event) {
    arrow.style.translate = `${event.clientX}px ${event.clientY}px`;
    if (!overlay.isConnected) {
      document.body.append(overlay);
      overlay.showPopover();
    }
  }

  document.addEventListener('pointermove', move, true);
  document.addEventListener('pointerdown', event => {
    move(event);
    ring.style.translate = `${event.clientX}px ${event.clientY}px`;
    ring.getAnimations().forEach(animation => animation.cancel());
    ring.animate([{ transform: 'scale(.7)', opacity: 1 }, { transform: 'scale(1.55)', opacity: 0 }],
      { duration: 450, easing: 'ease-out' });
  }, true);
  document.addEventListener('toggle', event => {
    if (event.target instanceof HTMLDialogElement && event.newState === 'open' && overlay.isConnected) {
      overlay.hidePopover();
      overlay.showPopover();
    }
  }, true);
}

async function setDemoCaption(page, text) {
  await page.evaluate(value => {
    let banner = document.querySelector('#demo-caption');
    if (!value) {
      banner?.hidePopover();
      return;
    }
    if (!banner) {
      banner = document.createElement('div');
      banner.id = 'demo-caption';
      banner.setAttribute('popover', 'manual');
      Object.assign(banner.style, {
        position: 'fixed', inset: 'auto 24px 12px', margin: '0 auto',
        color: '#fff', background: '#222', border: '1px solid #fff', padding: '7px 12px',
        maxWidth: '90vw', pointerEvents: 'none', font: '16px system-ui, sans-serif',
      });
      document.body.append(banner);
    }
    banner.textContent = value;
    if (!banner.matches(':popover-open')) banner.showPopover();
  }, text);
}

module.exports = { installDemoCursor, setDemoCaption };
