// Display-only calendar conversion. Both dates are computed in the same time zone.
function lessonDateNote(start,end,timeZone,lang,locale,calendar){
 const names={
  fa:['میلادی','شمسی'],en:['Gregorian','Solar Hijri'],zh:['公历','伊朗太阳历'],
  tr:['Miladi','Hicri Şemsi'],ru:['Григорианский','Солнечная хиджра'],
  uk:['Григоріанський','Сонячна хіджра'],ar:['ميلادي','هجري شمسي']
 };
 const other=calendar==='persian'?'gregory':'persian';
 const formatter=new Intl.DateTimeFormat(locale,{calendar:other,timeZone,year:'numeric',month:'short',day:'numeric',numberingSystem:'latn'});
 const first=formatter.format(new Date(start));
 const last=end==null?first:formatter.format(new Date(end));
 const label=(names[lang]||names.en)[other==='gregory'?0:1];
 return label+': '+first+(first!==last?' – '+last:'');
}
