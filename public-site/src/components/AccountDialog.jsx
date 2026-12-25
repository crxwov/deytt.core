import '../cabinet.css';
import { useEffect, useRef } from 'react';

export default function AccountDialog({ children, onClose, label, className = '' }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog.open) dialog.showModal();
  }, []);

  return (
    <dialog
      ref={ref}
      className={'deytt-cabinet-theme cabinet-dialog ' + className}
      aria-label={label}
      closedby="any"
      onClose={onClose}
    >
      {children}
    </dialog>
  );
}
