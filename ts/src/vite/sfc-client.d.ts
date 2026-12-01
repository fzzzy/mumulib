// Tells TypeScript that importing a .sfc.html file gives the component's
// class. Projects that use the plugin reference this file, the same way they
// reference vite/client:
//
//     /// <reference types="mumulib/sfc-client" />
declare module '*.sfc.html' {
  const component: CustomElementConstructor
  export default component
}
