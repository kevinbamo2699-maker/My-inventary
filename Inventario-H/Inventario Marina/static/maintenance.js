// Selección de órdenes y exportación masiva a PDF o Excel.
document.addEventListener("DOMContentLoaded", () => {
  const selectAll = document.getElementById("select-all-orders");
  const checkboxes = Array.from(document.querySelectorAll(".order-select"));
  const countLabel = document.getElementById("selected-count");
  const exportForm = document.getElementById("bulk-export-form");
  const idsContainer = document.getElementById("bulk-export-ids");
  const formatInput = document.getElementById("bulk-export-format");

  function selectedCheckboxes() {
    return checkboxes.filter((checkbox) => checkbox.checked);
  }

  function syncSelection() {
    const selected = selectedCheckboxes();
    if (countLabel) {
      countLabel.textContent = selected.length
        ? `${selected.length} seleccionada(s)`
        : "Ninguna seleccionada";
    }
    if (selectAll && checkboxes.length) {
      selectAll.checked = selected.length === checkboxes.length;
      selectAll.indeterminate = selected.length > 0 && selected.length < checkboxes.length;
    }
  }

  if (selectAll) {
    selectAll.addEventListener("change", () => {
      checkboxes.forEach((checkbox) => {
        checkbox.checked = selectAll.checked;
      });
      syncSelection();
    });
  }

  checkboxes.forEach((checkbox) => {
    checkbox.addEventListener("change", syncSelection);
  });
  syncSelection();

  document.querySelectorAll("[data-export-format]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      const selected = selectedCheckboxes();
      if (!selected.length) {
        window.alert("Selecciona al menos una orden de servicio para exportar.");
        return;
      }
      if (!exportForm || !idsContainer || !formatInput) return;
      formatInput.value = button.dataset.exportFormat;
      idsContainer.replaceChildren(
        ...selected.map((checkbox) => {
          const input = document.createElement("input");
          input.type = "hidden";
          input.name = "order_ids";
          input.value = checkbox.value;
          return input;
        })
      );
      exportForm.submit();
    });
  });
});
