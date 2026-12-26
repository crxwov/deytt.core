import React, { useEffect, useState } from 'react';
import QRCode from 'qrcode';

export default function LocalQrCode({ value, size = 180, color = '#111418', bgColor = '#ffffff', alt = 'QR Code', className = '' }) {
  const [dataUrl, setDataUrl] = useState('');

  useEffect(() => {
    let active = true;
    if (!value) {
      setDataUrl('');
      return undefined;
    }
    QRCode.toDataURL(String(value), {
      width: size,
      margin: 1,
      errorCorrectionLevel: 'M',
      color: { dark: color, light: bgColor },
    })
      .then((url) => {
        if (active) setDataUrl(url);
      })
      .catch(() => {
        if (active) setDataUrl('');
      });
    return () => {
      active = false;
    };
  }, [value, size, color, bgColor]);

  if (!dataUrl) {
    return <div className={className} aria-label={alt} />;
  }
  return <img src={dataUrl} alt={alt} className={className} />;
}
