document.addEventListener('DOMContentLoaded', () => {
    const revealBtn = document.getElementById('reveal-qr-btn');
    const qrResult = document.getElementById('qr-result');
    const qrImg = document.getElementById('qr-img');
    const refreshBtn = document.getElementById('refresh-qr-btn');
    const hideBtn = document.getElementById('hide-qr-btn');
    const copyBtn = document.getElementById('copy-upi-btn');
    const upiVal = document.getElementById('upi-val');

    let currentToken = null;

    async function fetchAndShowQR(targetButton) {
        const originalText = targetButton.textContent;
        targetButton.textContent = 'Generating one-time access…';
        targetButton.disabled = true;

        try {
            const resp = await fetch('/api/support/upi-qr/reveal', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' }
            });
            const data = await resp.json();

            if (resp.ok && data.token) {
                currentToken = data.token;
                qrImg.src = `/api/support/upi-qr/img/${data.token}.png`;
                qrResult.style.display = 'block';
                if (revealBtn) {
                    revealBtn.style.display = 'none';
                }
            } else {
                alert(data.message || 'Unable to generate QR code right now. Please try again later.');
            }
        } catch (err) {
            alert('Network error. Please try again.');
        } finally {
            targetButton.textContent = originalText;
            targetButton.disabled = false;
        }
    }

    if (revealBtn) {
        revealBtn.addEventListener('click', () => {
            if (currentToken && qrImg.src) {
                qrResult.style.display = 'block';
                revealBtn.style.display = 'none';
            } else {
                fetchAndShowQR(revealBtn);
            }
        });
    }

    if (refreshBtn) {
        refreshBtn.addEventListener('click', () => {
            fetchAndShowQR(refreshBtn);
        });
    }

    if (hideBtn) {
        hideBtn.addEventListener('click', () => {
            qrResult.style.display = 'none';
            if (revealBtn) {
                revealBtn.style.display = 'block';
                revealBtn.textContent = 'Show scan-to-pay QR';
            }
        });
    }

    if (copyBtn && upiVal) {
        copyBtn.addEventListener('click', async () => {
            try {
                await navigator.clipboard.writeText(upiVal.textContent.trim());
                const prev = copyBtn.textContent;
                copyBtn.textContent = 'Copied!';
                setTimeout(() => { copyBtn.textContent = prev; }, 2000);
            } catch (e) {
                const range = document.createRange();
                range.selectNode(upiVal);
                window.getSelection().removeAllRanges();
                window.getSelection().addRange(range);
            }
        });
    }
});
