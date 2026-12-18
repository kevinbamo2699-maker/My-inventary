document.addEventListener("DOMContentLoaded", () => {
  const startDate = document.getElementById("start_date");
  const endDate = document.getElementById("end_date");
  const duration = document.getElementById("duration_days");
  const tableBody = document.querySelector("#materials-table tbody");
  const conditionOptions = Array.from(document.querySelectorAll(".condition-option"));

  function updateDuration() {
    if (!startDate.value || !endDate.value) {
      duration.value = "0";
      return;
    }

    const start = new Date(`${startDate.value}T00:00:00`);
    const end = new Date(`${endDate.value}T00:00:00`);
    const difference = Math.round((end - start) / 86400000);
    duration.value = difference >= 0 ? String(difference) : "0";
  }

  function addMaterialRow() {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td><input class="form-control" name="material_quantity" type="number" min="1"></td>
      <td><input class="form-control" name="material_description"></td>
      <td><button class="btn btn-sm btn-outline-danger remove-material" type="button" aria-label="Eliminar fila">×</button></td>
    `;
    tableBody.appendChild(row);
  }

  startDate.addEventListener("change", updateDuration);
  endDate.addEventListener("change", updateDuration);
  document.getElementById("add-material").addEventListener("click", addMaterialRow);

  tableBody.addEventListener("click", (event) => {
    if (!event.target.classList.contains("remove-material")) return;
    if (tableBody.rows.length === 1) {
      tableBody.rows[0].querySelectorAll("input").forEach((input) => {
        input.value = "";
      });
      return;
    }
    event.target.closest("tr").remove();
  });

  conditionOptions.forEach((option) => {
    option.addEventListener("change", () => {
      conditionOptions.forEach((other) => {
        if (other !== option) other.checked = false;
      });
    });
  });

  const signatureCanvas = document.getElementById("received-signature-pad");
  if (signatureCanvas) {
    const signatureContext = signatureCanvas.getContext("2d");
    const signatureInput = document.getElementById("received_signature");
    const clearSignature = document.getElementById("clear-signature");
    const editSignature = document.getElementById("edit-signature");
    let drawing = false;
    let changed = false;

    function resizeSignatureCanvas() {
      const width = signatureCanvas.clientWidth;
      const height = 180;
      if (signatureCanvas.width !== Math.round(width)) {
        signatureCanvas.width = Math.round(width);
        signatureCanvas.height = height;
        signatureContext.fillStyle = "#ffffff";
        signatureContext.fillRect(0, 0, signatureCanvas.width, signatureCanvas.height);
        if (signatureInput.value) {
          const image = new Image();
          image.onload = () => signatureContext.drawImage(image, 0, 0, signatureCanvas.width, height);
          image.src = signatureInput.value;
        }
      }
      signatureContext.lineWidth = 2;
      signatureContext.lineCap = "round";
      signatureContext.lineJoin = "round";
      signatureContext.strokeStyle = "#111111";
    }

    function canvasPoint(event) {
      const rect = signatureCanvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    }

    function saveSignature() {
      signatureInput.value = signatureCanvas.toDataURL("image/png");
    }

    resizeSignatureCanvas();
    window.addEventListener("resize", resizeSignatureCanvas);

    signatureCanvas.addEventListener("pointerdown", (event) => {
      drawing = true;
      changed = true;
      signatureCanvas.setPointerCapture(event.pointerId);
      const point = canvasPoint(event);
      signatureContext.beginPath();
      signatureContext.moveTo(point.x, point.y);
    });
    signatureCanvas.addEventListener("pointermove", (event) => {
      if (!drawing) return;
      const point = canvasPoint(event);
      signatureContext.lineTo(point.x, point.y);
      signatureContext.stroke();
    });
    signatureCanvas.addEventListener("pointerup", () => {
      if (!drawing) return;
      drawing = false;
      if (changed) saveSignature();
    });
    signatureCanvas.addEventListener("pointercancel", () => {
      drawing = false;
    });

    clearSignature.addEventListener("click", () => {
      signatureContext.clearRect(0, 0, signatureCanvas.width, signatureCanvas.height);
      signatureContext.fillStyle = "#ffffff";
      signatureContext.fillRect(0, 0, signatureCanvas.width, signatureCanvas.height);
      signatureInput.value = "";
      changed = false;
    });
    editSignature.addEventListener("click", () => {
      clearSignature.click();
      signatureCanvas.focus();
    });
  }

  updateDuration();
});
