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
const lineTelephoneField = document.getElementById("line-telephone-field");
const lineTelephone = document.getElementById("line_telephone");
const imeiField = document.getElementById("imei-field");
const imei = document.getElementById("imei");

if (equipmentType) {
  const updateContractField = () => {
    const type = equipmentType.value.toUpperCase();
    const isCellular = type === "CELULARES";
    const isMobile = isCellular || type === "TELEFONO";
    if (contractField) {
      contractField.hidden = !isCellular;
      if (!isCellular) {
        const contract = document.getElementById("por_contrato");
        if (contract) contract.checked = false;
      }
    }
    [lineTelephoneField, imeiField].forEach((field) => {
      if (field) field.hidden = !isMobile;
    });
    [lineTelephone, imei].forEach((field) => {
      if (field) field.required = isMobile;
    });
    if (!isMobile) {
      if (lineTelephone) lineTelephone.value = "";
      if (imei) imei.value = "";
    }
  };

  equipmentType.addEventListener("change", updateContractField);
  updateContractField();
}
