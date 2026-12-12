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

  updateDuration();
});
