# Eltariff preview fixtures

Public tariff responses retrieved on 4 December 2026, reduced to one
representative consumption tariff per operator:

- [Göteborg Energi Nät](https://api.goteborgenergi.cloud/gridtariff/v0/tariffs):
  GNM63, annual fixed fee and a separate demand component.
- [Halmstads Energi och Miljö Nät](https://api-corp.hem.se/common-information/v1/grid-tariff/tariffs):
  apartment tariff, annual fixed fee and a single-reference fixed cost function.
- [Falu Elnät](https://api.grid-tariff.bitv.is/pub/falu-elnat/v0/tariffs):
  apartment tariff, monthly fixed fee, four-decimal transfer rate and dated tax
  and demand components.

Each JSON file records its source, retrieval date, `/info` response and reduced
`/tariffs` response. Descriptions and calendar pattern definitions are omitted;
the preview deliberately does not evaluate recurring schedules. These are
public price lists, not user/HA configuration.
Tests run offline. Mutated copies exercise malformed data and other boundaries;
passing them does not certify every tariff, live availability or invoice results.
