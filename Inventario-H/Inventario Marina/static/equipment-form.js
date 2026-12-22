const areaSearch = document.getElementById("area-search");
const areaId = document.getElementById("area_id");
const areaOptions = document.getElementById("areas-options");

if (areaSearch && areaId && areaOptions) {
  const normalize = (value) =>
    value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  const options = Array.from(areaOptions.options);
  const syncAreaId = () => {
    const selectedArea = options.find(
      (option) => normalize(option.value) === normalize(areaSearch.value),
    );
    areaId.value = selectedArea ? selectedArea.dataset.areaId : "";
    areaSearch.setCustomValidity(
      areaSearch.value.trim() && !selectedArea
        ? "Selecciona un área de la lista."
        : "",
    );
  };

  areaSearch.addEventListener("input", syncAreaId);
  areaSearch.addEventListener("change", syncAreaId);
  areaSearch.form.addEventListener("submit", syncAreaId);
  syncAreaId();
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
    const isPhone = equipmentType.value.toUpperCase() === "CELULARES";
    contractField.hidden = !isPhone;
    if (!isPhone) {
      document.getElementById("por_contrato").checked = false;
    }
  };

  equipmentType.addEventListener("change", updateContractField);
  updateContractField();
}
