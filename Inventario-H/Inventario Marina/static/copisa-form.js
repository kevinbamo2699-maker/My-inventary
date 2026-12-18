const copisaAreaFilter = document.getElementById("area-filter");
const copisaAreaSelect = document.getElementById("location");

if (copisaAreaFilter && copisaAreaSelect) {
  const normalize = (value) =>
    value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const areaOptions = Array.from(copisaAreaSelect.options).slice(1);

  copisaAreaFilter.addEventListener("input", () => {
    const filter = normalize(copisaAreaFilter.value.trim());
    areaOptions.forEach((option) => {
      option.hidden = !normalize(option.textContent).includes(filter);
    });
  });
}
