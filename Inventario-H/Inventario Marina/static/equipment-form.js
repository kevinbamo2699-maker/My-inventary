const areaFilter = document.getElementById("area-filter");
const areaSelect = document.getElementById("area_id");

if (areaFilter && areaSelect) {
  const normalize = (value) =>
    value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const areaOptions = Array.from(areaSelect.options).slice(1);

  areaFilter.addEventListener("input", () => {
    const filter = normalize(areaFilter.value.trim());
    areaOptions.forEach((option) => {
      option.hidden = !normalize(option.textContent).includes(filter);
    });
  });
}

const equipmentStatus = document.getElementById("status");
const retirementReasonGroup = document.getElementById("retirement-reason-group");
const retirementReason = document.getElementById("retirement_reason");

if (equipmentStatus && retirementReasonGroup && retirementReason) {
  const updateRetirementReason = () => {
    const isRetired = equipmentStatus.value === "Baja";
    retirementReasonGroup.hidden = !isRetired;
    retirementReason.required = isRetired;
  };

  equipmentStatus.addEventListener("change", updateRetirementReason);
  updateRetirementReason();
}

const equipmentType = document.getElementById("equipment_type");
const contractField = document.getElementById("contract-field");

if (equipmentType && contractField) {
  const updateContractField = () => {
    const isPhone = equipmentType.value === "Celulares";
    contractField.hidden = !isPhone;
    if (!isPhone) {
      document.getElementById("por_contrato").checked = false;
    }
  };

  equipmentType.addEventListener("change", updateContractField);
  updateContractField();
}
