(() => {
  const form = document.querySelector("[data-room-inspection-form]");
  if (!form) return;

  const canvas = form.querySelector("#supervisor-signature");
  const signatureInput = form.querySelector("#signature_data");
  const supervisorName = form.querySelector("#supervisor_name");
  const errorMessage = form.querySelector("[data-signature-error]");
  const context = canvas.getContext("2d");
  let isDrawing = false;
  let hasSignature = false;
  let previousPoint = null;

  function pointFor(event) {
    const bounds = canvas.getBoundingClientRect();
    return {
      x: (event.clientX - bounds.left) * canvas.width / bounds.width,
      y: (event.clientY - bounds.top) * canvas.height / bounds.height,
    };
  }

  function setStrokeStyle() {
    const bounds = canvas.getBoundingClientRect();
    context.strokeStyle = "#18364a";
    context.fillStyle = "#18364a";
    context.lineWidth = Math.max(3, 3 * canvas.width / bounds.width);
    context.lineCap = "round";
    context.lineJoin = "round";
  }

  canvas.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    setStrokeStyle();
    isDrawing = true;
    hasSignature = true;
    previousPoint = pointFor(event);
    context.beginPath();
    context.arc(
      previousPoint.x,
      previousPoint.y,
      context.lineWidth / 2,
      0,
      Math.PI * 2,
    );
    context.fill();
    canvas.setPointerCapture(event.pointerId);
    errorMessage.textContent = "";
  });

  canvas.addEventListener("pointermove", (event) => {
    if (!isDrawing) return;
    const nextPoint = pointFor(event);
    setStrokeStyle();
    context.beginPath();
    context.moveTo(previousPoint.x, previousPoint.y);
    context.lineTo(nextPoint.x, nextPoint.y);
    context.stroke();
    previousPoint = nextPoint;
  });

  function stopDrawing() {
    isDrawing = false;
    previousPoint = null;
  }

  canvas.addEventListener("pointerup", stopDrawing);
  canvas.addEventListener("pointercancel", stopDrawing);
  canvas.addEventListener("lostpointercapture", stopDrawing);

  form.querySelector("[data-signature-clear]").addEventListener("click", () => {
    context.clearRect(0, 0, canvas.width, canvas.height);
    signatureInput.value = "";
    hasSignature = false;
    errorMessage.textContent = "";
  });

  form.addEventListener("submit", (event) => {
    if (!supervisorName.value.trim()) {
      event.preventDefault();
      supervisorName.focus();
      return;
    }
    if (!hasSignature) {
      event.preventDefault();
      errorMessage.textContent = "Dibuja la firma antes de guardar.";
      canvas.focus();
      return;
    }
    signatureInput.value = canvas.toDataURL("image/png");
  });
})();
