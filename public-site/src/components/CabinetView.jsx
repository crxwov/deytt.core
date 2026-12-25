import React, { useState } from 'react';
import {
  Shield,
  Zap,
  Radio,
  Server,
  Download,
  Copy,
  Check,
  QrCode,
  Smartphone,
  Monitor,
  RefreshCw,
  LogOut,
  Send,
  MessageSquare,
  HelpCircle,
  ExternalLink,
  ChevronRight,
  Sliders,
  AlertCircle,
  X,
  FileText,
  Clock,
  Sparkles,
  Wifi,
  HardDrive
} from 'lucide-react';

export default function CabinetView({
  user,
  onLogout,
  onOpenCheckout,
  onBackToSite,
  initialTab = 'keys'
}) {
  const [activeCabinetTab, setActiveCabinetTab] = useState(() => {
    try {
      const p = new URLSearchParams(window.location.search).get('cab_tab');
      return ['keys', 'devices', 'downloads'].includes(p) ? p : initialTab;
    } catch {
      return initialTab;
    }
  });
  const [selectedProtocol, setSelectedProtocol] = useState('vless'); // 'vless' | 'hysteria' | 'trojan' | 'awg' | 'mtproto'
  const [copiedKey, setCopiedKey] = useState(null);
  const [qrModalKey, setQrModalKey] = useState(null);
  const [isSupportChatOpen, setIsSupportChatOpen] = useState(false);
  const [supportMessages, setSupportMessages] = useState([
    {
      id: 1,
      sender: 'support',
      text: 'здравствуйте! это служба поддержки deytt. чем мы можем вам помочь?',
      time: '12:00'
    }
  ]);
  const [supportInput, setSupportInput] = useState('');
  const [devicesList, setDevicesList] = useState([
    {
      id: 'dev_win',
      name: 'Windows 11 PC · DeyttConnect v0.11.118',
      platform: 'windows',
      ip: '185.196.x.x (Амстердам)',
      lastActive: 'активен прямо сейчас',
      traffic: '34.2 ГБ',
      isCurrent: true
    },
    {
      id: 'dev_android',
      name: 'Android Phone · Pixel 8',
      platform: 'android',
      ip: '185.196.x.x (Франкфурт)',
      lastActive: '1 час назад',
      traffic: '14.0 ГБ',
      isCurrent: false
    }
  ]);

  // Sample authentic keys data
  const subscriptionToken = 'd8f92a4c10e7b88931a29f8c4401e';
  const subUrl = `https://getmy.deytt.space/sub/token/${subscriptionToken}`;

  const vlessKey = `vless://8f3a9e10-4492-4911-b8aa-891928374921@nl.deytt.space:443?security=reality&sni=google.com&fp=chrome&pbk=8Xq1Bv7K9Lm2P0oQz4Rt6Ws8Ux9Za1C3e5G7i9K1m3O&sid=10fe48bc&type=tcp#deytt-nl-reality`;
  const hysteriaKey = `hysteria2://deytt_auth_token_${subscriptionToken.slice(0, 8)}@deytt.space:443/?sni=deytt.space&insecure=0#deytt-quic-europe`;
  const trojanKey = `trojan://deytt_sec_pwd_${subscriptionToken.slice(0, 8)}@de.deytt.space:443?security=tls&sni=de.deytt.space#deytt-de-trojan`;

  const awgConfContent = `[Interface]
PrivateKey = aAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
Address = 10.8.0.42/32
DNS = 1.1.1.1, 8.8.8.8
Jc = 4
Jmin = 50
Jmax = 1000
S1 = 68
S2 = 142
H1 = 1
H2 = 2
H3 = 3
H4 = 4

[Peer]
PublicKey = bBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=
Endpoint = nl.deytt.space:51820
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25`;

  const handleCopy = (text, keyId) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(keyId);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const handleDownloadAwg = () => {
    const blob = new Blob([awgConfContent], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'deytt-amneziawg.conf';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    setCopiedKey('awg-download');
    setTimeout(() => setCopiedKey(null), 2500);
  };

  const handleDisconnectDevice = (devId) => {
    setDevicesList(devicesList.filter((d) => d.id !== devId));
  };

  const handleSendSupportMessage = (e) => {
    e.preventDefault();
    if (!supportInput.trim()) return;

    const userMsg = {
      id: Date.now(),
      sender: 'user',
      text: supportInput.trim(),
      time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    setSupportMessages((prev) => [...prev, userMsg]);
    setSupportInput('');

    // Auto reply
    setTimeout(() => {
      const replyMsg = {
        id: Date.now() + 1,
        sender: 'support',
        text: 'ваше обращение принято дежурным инженером. если вам нужна срочная помощь, наш прямой контакт в Telegram: @deytt_support',
        time: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      };
      setSupportMessages((prev) => [...prev, replyMsg]);
    }, 1000);
  };

  return (
    <div className="cabinet-root">
      {/* Top Bar for Cabinet */}
      <div className="cabinet-top-bar">
        <div className="container cabinet-top-inner">
          <div className="cabinet-user-badge">
            <button className="btn-back-to-site" onClick={onBackToSite}>
              ← на сайт deytt
            </button>
            <div className="user-avatar-circle overflow-hidden">
              {user?.avatar && (user.avatar.startsWith('http') || user.avatar.includes('/')) ? (
                <img src={user.avatar} alt="avatar" className="w-full h-full object-cover" referrerPolicy="no-referrer" />
              ) : (
                user?.avatar || (user?.username ? user.username.replace('@', '')[0]?.toUpperCase() : 'U')
              )}
            </div>
            <div className="user-info-text">
              <span className="user-tg-handle">{user?.username || '@deytt_user'}</span>
              <span className="user-email-sub">{user?.email || 'user@deytt.space'}</span>
            </div>
          </div>

          <div className="cabinet-top-actions">
            <button
              className="btn-cabinet-support-toggle"
              onClick={() => setIsSupportChatOpen(true)}
            >
              <MessageSquare size={14} style={{ color: 'var(--accent-sky)' }} />
              <span>поддержка</span>
            </button>
            <button className="btn-cabinet-logout" onClick={onLogout} title="Выйти из аккаунта">
              <LogOut size={14} />
              <span>выйти</span>
            </button>
          </div>
        </div>
      </div>

      <div className="container cabinet-main-container">
        {/* Subscription Status Card */}
        <div className="cabinet-sub-card">
          <div className="sub-card-left">
            <div className="sub-status-pill">
              <span className="pulse-dot" />
              <span>подписка активна</span>
            </div>
            <div className="sub-days-counter">
              <span className="counter-val">{user?.daysLeft || 60}</span>
              <span className="counter-unit">суток</span>
            </div>
            <span className="sub-expire-date">
              действует до {user?.expireDate || '18 ноября 2026'} · автопродление выключено
            </span>
          </div>

          <div className="sub-card-middle">
            <div className="sub-metric-box">
              <span className="metric-label">текущий тариф</span>
              <span className="metric-value-highlight">{user?.plan || 'deytt./plus'}</span>
              <span className="metric-sub">все протоколы включены</span>
            </div>

            <div className="sub-metric-box">
              <span className="metric-label">устройства</span>
              <span className="metric-value">
                {devicesList.length} из {user?.devicesLimit || 3}
              </span>
              <div className="devices-progress-track">
                <div
                  className="devices-progress-fill"
                  style={{
                    width: `${Math.min(100, (devicesList.length / (user?.devicesLimit || 3)) * 100)}%`
                  }}
                />
              </div>
            </div>

            <div className="sub-metric-box">
              <span className="metric-label">трафик</span>
              <span className="metric-value">безлимитно</span>
              <span className="metric-sub">использовано: 48.2 ГБ</span>
            </div>
          </div>

          <div className="sub-card-right">
            <button className="btn-renew-sub" onClick={onOpenCheckout}>
              <RefreshCw size={14} />
              <span>продлить подписку</span>
            </button>
            <button className="btn-change-tariff" onClick={onOpenCheckout}>
              <span>сменить тариф</span>
            </button>
          </div>
        </div>

        {/* Section Navigation Tabs */}
        <div className="cabinet-nav-tabs">
          <button
            className={`cabinet-nav-tab ${activeCabinetTab === 'keys' ? 'active' : ''}`}
            onClick={() => setActiveCabinetTab('keys')}
          >
            <Zap size={15} />
            <span>ключи и конфигурации</span>
          </button>
          <button
            className={`cabinet-nav-tab ${activeCabinetTab === 'devices' ? 'active' : ''}`}
            onClick={() => setActiveCabinetTab('devices')}
          >
            <Smartphone size={15} />
            <span>устройства ({devicesList.length}/{user?.devicesLimit || 3})</span>
          </button>
          <button
            className={`cabinet-nav-tab ${activeCabinetTab === 'downloads' ? 'active' : ''}`}
            onClick={() => setActiveCabinetTab('downloads')}
          >
            <Download size={15} />
            <span>скачать ./connect</span>
          </button>
        </div>

        {/* TAB 1: KEYS & CONFIGURATIONS */}
        {activeCabinetTab === 'keys' && (
          <div className="cabinet-tab-content">
            {/* Quick 1-Click Subscription Link Banner */}
            <div className="sub-link-banner">
              <div className="banner-badge">рекомендуемый способ подключения</div>
              <div className="banner-content-row">
                <div className="banner-text">
                  <h4>универсальная ссылка подписки (Happ / Sing-box / v2rayN)</h4>
                  <p>
                    содержит все шлюзы (Нидерланды, Германия, Финляндия, Италия, Россия). автоматически обновляет маршруты при изменениях.
                  </p>
                </div>
                <div className="banner-actions">
                  <button
                    className="btn-action-primary"
                    onClick={() => handleCopy(subUrl, 'sub-url')}
                  >
                    {copiedKey === 'sub-url' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                    <span>{copiedKey === 'sub-url' ? 'скопировано!' : 'скопировать ссылку'}</span>
                  </button>
                  <button
                    className="btn-action-secondary"
                    onClick={() => setQrModalKey({ title: 'Ссылка подписки Happ', key: subUrl })}
                  >
                    <QrCode size={14} />
                    <span>QR-код</span>
                  </button>
                </div>
              </div>
            </div>

            {/* Individual Protocols Selector */}
            <div className="protocol-pills-row">
              <button
                className={`proto-pill ${selectedProtocol === 'vless' ? 'active' : ''}`}
                onClick={() => setSelectedProtocol('vless')}
              >
                VLESS Reality
              </button>
              <button
                className={`proto-pill ${selectedProtocol === 'hysteria' ? 'active' : ''}`}
                onClick={() => setSelectedProtocol('hysteria')}
              >
                Hysteria 2 (QUIC)
              </button>
              <button
                className={`proto-pill ${selectedProtocol === 'trojan' ? 'active' : ''}`}
                onClick={() => setSelectedProtocol('trojan')}
              >
                Trojan TLS
              </button>
              <button
                className={`proto-pill ${selectedProtocol === 'awg' ? 'active' : ''}`}
                onClick={() => setSelectedProtocol('awg')}
              >
                AmneziaWG (.conf)
              </button>
              <button
                className={`proto-pill ${selectedProtocol === 'mtproto' ? 'active' : ''}`}
                onClick={() => setSelectedProtocol('mtproto')}
              >
                Telegram MTProto
              </button>
            </div>

            {/* Protocol Card Detail */}
            <div className="protocol-detail-card">
              {selectedProtocol === 'vless' && (
                <div>
                  <div className="proto-card-head">
                    <div>
                      <span className="proto-tag">стелс-режим · anti-dpi</span>
                      <h4>VLESS Reality (порт 443 · SNI google.com)</h4>
                      <p>
                        маскировка трафика под обычный веб-серфинг без видимых признаков VPN. идеально для провайдеров с глубокой фильтрацией.
                      </p>
                    </div>
                    <div className="proto-head-btns">
                      <button
                        className="btn-copy-code"
                        onClick={() => handleCopy(vlessKey, 'vless')}
                      >
                        {copiedKey === 'vless' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                        <span>{copiedKey === 'vless' ? 'скопировано' : 'скопировать ключ'}</span>
                      </button>
                      <button
                        className="btn-qr-code"
                        onClick={() => setQrModalKey({ title: 'VLESS Reality ключ', key: vlessKey })}
                      >
                        <QrCode size={14} />
                      </button>
                    </div>
                  </div>
                  <pre className="key-code-block">{vlessKey}</pre>
                </div>
              )}

              {selectedProtocol === 'hysteria' && (
                <div>
                  <div className="proto-card-head">
                    <div>
                      <span className="proto-tag">максимальная скорость · udp-quic</span>
                      <h4>Hysteria 2 (UDP-QUIC Brutal Congestion)</h4>
                      <p>
                        моментальная передача данных и просмотр 4K видео даже при 30%+ потерях пакетов у мобильных операторов.
                      </p>
                    </div>
                    <div className="proto-head-btns">
                      <button
                        className="btn-copy-code"
                        onClick={() => handleCopy(hysteriaKey, 'hysteria')}
                      >
                        {copiedKey === 'hysteria' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                        <span>{copiedKey === 'hysteria' ? 'скопировано' : 'скопировать ключ'}</span>
                      </button>
                      <button
                        className="btn-qr-code"
                        onClick={() => setQrModalKey({ title: 'Hysteria 2 ключ', key: hysteriaKey })}
                      >
                        <QrCode size={14} />
                      </button>
                    </div>
                  </div>
                  <pre className="key-code-block">{hysteriaKey}</pre>
                </div>
              )}

              {selectedProtocol === 'trojan' && (
                <div>
                  <div className="proto-card-head">
                    <div>
                      <span className="proto-tag">классический tls · надежность</span>
                      <h4>Trojan TLS (Германия · Франкфурт)</h4>
                      <p>
                        проверенный протокол с полной эмуляцией HTTPS сессии на доверенном домене с валидным сертификатом.
                      </p>
                    </div>
                    <div className="proto-head-btns">
                      <button
                        className="btn-copy-code"
                        onClick={() => handleCopy(trojanKey, 'trojan')}
                      >
                        {copiedKey === 'trojan' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                        <span>{copiedKey === 'trojan' ? 'скопировано' : 'скопировать ключ'}</span>
                      </button>
                      <button
                        className="btn-qr-code"
                        onClick={() => setQrModalKey({ title: 'Trojan TLS ключ', key: trojanKey })}
                      >
                        <QrCode size={14} />
                      </button>
                    </div>
                  </div>
                  <pre className="key-code-block">{trojanKey}</pre>
                </div>
              )}

              {selectedProtocol === 'awg' && (
                <div>
                  <div className="proto-card-head">
                    <div>
                      <span className="proto-tag">обход белых списков · amneziawg</span>
                      <h4>AmneziaWG конфигурация (.conf)</h4>
                      <p>
                        специальные обфусцированные параметры (Jc, Jmin, Jmax, S1, S2, H1..H4) против блокировок WireGuard.
                      </p>
                    </div>
                    <div className="proto-head-btns">
                      <button className="btn-action-primary" onClick={handleDownloadAwg}>
                        {copiedKey === 'awg-download' ? <Check size={14} style={{ color: '#10b981' }} /> : <Download size={14} />}
                        <span>{copiedKey === 'awg-download' ? 'скачано!' : 'скачать .conf'}</span>
                      </button>
                      <button
                        className="btn-copy-code"
                        onClick={() => handleCopy(awgConfContent, 'awg-raw')}
                      >
                        {copiedKey === 'awg-raw' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                        <span>{copiedKey === 'awg-raw' ? 'скопировано' : 'скопировать текст'}</span>
                      </button>
                    </div>
                  </div>
                  <pre className="key-code-block conf-block">{awgConfContent}</pre>
                </div>
              )}

              {selectedProtocol === 'mtproto' && (
                <div>
                  <div className="proto-card-head">
                    <div>
                      <span className="proto-tag">telegram без vpn · 1 клик</span>
                      <h4>Встроенный Telegram MTProto Proxy (ee secret)</h4>
                      <p>
                        подключите прямо сейчас в Telegram без необходимости запускать сторонние программы и расходовать аккумулятор.
                      </p>
                    </div>
                    <div className="proto-head-btns">
                      <a href="https://t.me/deyttbot" target="_blank" rel="noreferrer" className="btn-action-primary">
                        <Send size={14} />
                        <span>получить в @deyttbot</span>
                      </a>
                    </div>
                  </div>
                  <pre className="key-code-block">узлы: nl · de · fi · ru · порт 2053 · fake-tls (front.deytt.space)</pre>
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: CONNECTED DEVICES */}
        {activeCabinetTab === 'devices' && (
          <div className="cabinet-tab-content">
            <div className="devices-header-row">
              <div>
                <h3>подключенные устройства</h3>
                <p>управляйте активными сессиями на компьютерах и мобильных телефонах</p>
              </div>
              <button
                className="btn-action-secondary"
                onClick={() => setDevicesList([])}
                disabled={devicesList.length === 0}
              >
                <span>сбросить все сессии</span>
              </button>
            </div>

            <div className="devices-grid">
              {devicesList.map((dev) => (
                <div key={dev.id} className="device-card">
                  <div className="device-card-left">
                    <div className="device-icon-box">
                      {dev.platform === 'windows' ? (
                        <Monitor size={20} style={{ color: 'var(--accent-sky)' }} />
                      ) : (
                        <Smartphone size={20} style={{ color: 'var(--accent-sky)' }} />
                      )}
                    </div>
                    <div className="device-meta">
                      <div className="device-title-row">
                        <span className="device-name">{dev.name}</span>
                        {dev.isCurrent && <span className="current-badge">это устройство</span>}
                      </div>
                      <div className="device-details-row">
                        <span>шлюз: {dev.ip}</span>
                        <span>·</span>
                        <span>активность: {dev.lastActive}</span>
                        <span>·</span>
                        <span>трафик: {dev.traffic}</span>
                      </div>
                    </div>
                  </div>

                  <button
                    className="btn-disconnect-dev"
                    onClick={() => handleDisconnectDevice(dev.id)}
                  >
                    <span>отключить</span>
                  </button>
                </div>
              ))}

              {devicesList.length === 0 && (
                <div className="empty-devices-state">
                  <AlertCircle size={28} style={{ color: 'var(--text-muted)' }} />
                  <p>нет активных подключений. скопируйте ключ или скачайте клиент для старта.</p>
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: DOWNLOADS (Direct Official Artifacts) */}
        {activeCabinetTab === 'downloads' && (
          <div className="cabinet-tab-content">
            <div className="downloads-overview-grid">
              {/* Windows Client */}
              <div className="download-product-card">
                <div className="prod-badge">десктоп · windows 10/11</div>
                <div className="prod-icon-row">
                  <Monitor size={28} style={{ color: 'var(--accent-sky)' }} />
                  <h4>клиент deytt./connect</h4>
                </div>
                <p>
                  нативный Avalonia UI с WebGL-атласом маршрутов, фоновой системной службой, smart split-tunneling и защитой UserSID.
                </p>
                <div className="prod-meta-info">
                  <span>версия: <strong>v0.11.118</strong> (актуальная)</span>
                  <span>тип: официальный установщик MSI</span>
                </div>
                <div className="prod-buttons-row">
                  <a
                    href="https://deytt.space/connect/releases/DeyttConnect-0.11.118-setup.msi"
                    download
                    className="btn-action-primary"
                  >
                    <Download size={15} />
                    <span>скачать MSI (v0.11.118)</span>
                  </a>
                  <a
                    href="https://github.com/deytt/connect/releases"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="btn-action-secondary"
                  >
                    <ExternalLink size={13} />
                    <span>релизы на GitHub</span>
                  </a>
                </div>
              </div>

              {/* Android Client */}
              <div className="download-product-card">
                <div className="prod-badge">смартфоны · android 8+</div>
                <div className="prod-icon-row">
                  <Smartphone size={28} style={{ color: 'var(--accent-sky)' }} />
                  <h4>клиент deytt./connect</h4>
                </div>
                <p>
                  современный Jetpack Compose интерфейс, поддержка OpenFlux и AmneziaWG, Always-On VPN и нулевой расход батареи.
                </p>
                <div className="prod-meta-info">
                  <span>версия: <strong>universal release</strong></span>
                  <span>тип: подписанный универсальный APK</span>
                </div>
                <div className="prod-buttons-row">
                  <a
                    href="https://deytt.space/connect/releases/app-universal-release.apk"
                    download
                    className="btn-action-primary"
                  >
                    <Download size={15} />
                    <span>скачать APK (universal)</span>
                  </a>
                  <a
                    href="https://t.me/deyttbot"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="btn-action-secondary"
                  >
                    <Send size={13} />
                    <span>получить в боте</span>
                  </a>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* QR Code Modal */}
      {qrModalKey && (
        <div className="modal-backdrop" onClick={() => setQrModalKey(null)}>
          <div className="modal-box qr-modal-box" onClick={(e) => e.stopPropagation()}>
            <button className="modal-close-btn" onClick={() => setQrModalKey(null)}>
              <X size={18} />
            </button>
            <div className="qr-modal-head">
              <QrCode size={20} style={{ color: 'var(--accent-sky)' }} />
              <h3>{qrModalKey.title}</h3>
            </div>
            <p className="qr-modal-sub">наведите камеру телефона в приложении для быстрого импорта</p>

            <div className="qr-visual-box">
              <svg viewBox="0 0 180 180" width="180" height="180" className="qr-svg-view">
                <rect width="180" height="180" fill="#ffffff" rx="12" />
                {/* 3 Corner finders */}
                <rect x="14" y="14" width="44" height="44" fill="#0b0f19" rx="4" />
                <rect x="20" y="20" width="32" height="32" fill="#ffffff" rx="2" />
                <rect x="26" y="26" width="20" height="20" fill="#0b0f19" rx="2" />

                <rect x="122" y="14" width="44" height="44" fill="#0b0f19" rx="4" />
                <rect x="128" y="20" width="32" height="32" fill="#ffffff" rx="2" />
                <rect x="134" y="26" width="20" height="20" fill="#0b0f19" rx="2" />

                <rect x="14" y="122" width="44" height="44" fill="#0b0f19" rx="4" />
                <rect x="20" y="128" width="32" height="32" fill="#ffffff" rx="2" />
                <rect x="26" y="134" width="20" height="20" fill="#0b0f19" rx="2" />

                {/* Data blocks */}
                <rect x="68" y="18" width="10" height="10" fill="#0b0f19" />
                <rect x="88" y="18" width="10" height="10" fill="#0b0f19" />
                <rect x="68" y="38" width="14" height="14" fill="#0b0f19" />
                <rect x="92" y="38" width="18" height="10" fill="#0b0f19" />
                <rect x="18" y="68" width="10" height="18" fill="#0b0f19" />
                <rect x="38" y="68" width="14" height="10" fill="#0b0f19" />
                <rect x="58" y="68" width="10" height="10" fill="#0b0f19" />
                <rect x="74" y="68" width="22" height="22" fill="#2563eb" rx="3" />
                <rect x="106" y="68" width="10" height="10" fill="#0b0f19" />
                <rect x="126" y="68" width="14" height="14" fill="#0b0f19" />
                <rect x="150" y="68" width="10" height="18" fill="#0b0f19" />
                <rect x="68" y="100" width="18" height="10" fill="#0b0f19" />
                <rect x="96" y="100" width="18" height="18" fill="#0b0f19" />
                <rect x="124" y="100" width="10" height="10" fill="#0b0f19" />
                <rect x="68" y="120" width="10" height="18" fill="#0b0f19" />
                <rect x="142" y="120" width="18" height="10" fill="#0b0f19" />
                <rect x="68" y="148" width="18" height="18" fill="#0b0f19" />
                <rect x="96" y="148" width="10" height="14" fill="#0b0f19" />
                <rect x="116" y="148" width="18" height="10" fill="#0b0f19" />
                <rect x="144" y="148" width="14" height="14" fill="#0b0f19" />
              </svg>
            </div>

            <div className="qr-raw-wrap">
              <input type="text" readOnly value={qrModalKey.key} className="qr-raw-input" />
              <button
                className="btn-copy-code"
                onClick={() => handleCopy(qrModalKey.key, 'qr-modal')}
              >
                {copiedKey === 'qr-modal' ? <Check size={14} style={{ color: '#10b981' }} /> : <Copy size={14} />}
                <span>{copiedKey === 'qr-modal' ? 'скопировано' : 'копировать'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Support Chat Drawer */}
      {isSupportChatOpen && (
        <div className="support-drawer">
          <div className="support-drawer-head">
            <div className="support-head-left">
              <span className="support-status-dot" />
              <div>
                <h5>поддержка deytt</h5>
                <span>инженер онлайн</span>
              </div>
            </div>
            <button className="support-close-btn" onClick={() => setIsSupportChatOpen(false)}>
              <X size={16} />
            </button>
          </div>

          <div className="support-chat-body">
            {supportMessages.map((msg) => (
              <div key={msg.id} className={`chat-bubble ${msg.sender}`}>
                <p>{msg.text}</p>
                <span className="bubble-time">{msg.time}</span>
              </div>
            ))}
          </div>

          <form onSubmit={handleSendSupportMessage} className="support-input-row">
            <input
              type="text"
              placeholder="задайте вопрос..."
              value={supportInput}
              onChange={(e) => setSupportInput(e.target.value)}
            />
            <button type="submit" className="btn-send-support">
              <Send size={15} />
            </button>
          </form>

          <div className="support-drawer-footer">
            <a
              href="https://t.me/deytt_support"
              target="_blank"
              rel="noopener noreferrer"
              className="support-tg-link"
            >
              <span>или напишите напрямую в Telegram: @deytt_support</span>
              <ExternalLink size={12} />
            </a>
          </div>
        </div>
      )}
    </div>
  );
}
